"""Bound external calls and retain evidence independently of graph checkpoints."""

import asyncio
import hashlib
import json
import os
import re
from email.utils import parsedate_to_datetime
import sqlite3
import time
from pathlib import Path
from uuid import uuid4

from open_deep_research.configuration import Configuration


class ResearchExecutionError(RuntimeError):
    """An external stage failed within its configured execution limits."""


def safe_text(text, config=None):
    """Redact configured credentials from artifacts and public error summaries."""
    for key, value in os.environ.items():
        if value and len(value) > 10 and ("KEY" in key or "TOKEN" in key):
            text = text.replace(value, "[REDACTED]")
    for value in (config or {}).get("configurable", {}).get("apiKeys", {}).values():
        if isinstance(value, str) and len(value) > 10:
            text = text.replace(value, "[REDACTED]")
    return text


def task_directory(config):
    """Resolve an isolated directory without using external IDs as filesystem paths."""
    settings = Configuration.from_runnable_config(config)
    values = (config or {}).get("configurable", {})
    task_id = values.get("research_execution_id") or values.get("thread_id")
    if not task_id:
        raise ResearchExecutionError("A research execution ID is required to persist evidence and enforce search budgets")
    key = hashlib.sha256(str(task_id).encode()).hexdigest()[:32]
    directory = Path(settings.artifacts_dir).resolve() / key
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def persist_artifact(config, kind, identity, payload):
    """Atomically replace a deterministic artifact; never persist configuration keys."""
    directory = task_directory(config)
    name = hashlib.sha256(f"{kind}:{identity}".encode()).hexdigest()
    target = directory / f"{kind}-{name}.json"
    content = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    content = safe_text(content, config)
    temporary = directory / f".{name}-{uuid4().hex}.tmp"
    try:
        temporary.write_text(content, encoding="utf-8")
        # Windows denies atomic replace briefly if another worker is reading the file.
        for attempt in range(10):
            try:
                os.replace(temporary, target)
                break
            except PermissionError:
                if os.name != "nt" or attempt == 9:
                    raise
                time.sleep(0.02 * (attempt + 1))
    finally:
        temporary.unlink(missing_ok=True)
    return str(target)


def reserve_search_queries(config, count):
    """Atomically charge queries across concurrent researchers and process restarts."""
    settings = Configuration.from_runnable_config(config)
    values = (config or {}).get("configurable", {})
    ceiling = settings.max_search_queries
    if values.get("research_phase") == "initial" and settings.max_quality_revisions:
        ceiling -= min(settings.quality_search_reserve, max(0, ceiling - 1))
    unit = values.get("research_unit_id")
    unit_limit = values.get("research_unit_query_limit")
    with sqlite3.connect(task_directory(config) / "budget.sqlite", timeout=10) as db:
        db.execute("CREATE TABLE IF NOT EXISTS budget (id INTEGER PRIMARY KEY CHECK (id=1), used INTEGER NOT NULL)")
        db.execute("INSERT OR IGNORE INTO budget VALUES (1, 0)")
        db.execute("CREATE TABLE IF NOT EXISTS research_units (id TEXT PRIMARY KEY, used INTEGER NOT NULL, allocated INTEGER)")
        if "allocated" not in {row[1] for row in db.execute("PRAGMA table_info(research_units)")}:
            db.execute("ALTER TABLE research_units ADD COLUMN allocated INTEGER")
        if unit:
            db.execute("INSERT OR IGNORE INTO research_units(id,used,allocated) VALUES (?, 0, ?)", (unit, unit_limit))
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        used = db.execute("SELECT used FROM budget WHERE id=1").fetchone()[0]
        allowed = min(count, max(0, ceiling - used))
        if unit and unit_limit is not None:
            local_used, allocated = db.execute("SELECT used,allocated FROM research_units WHERE id=?", (unit,)).fetchone()
            # A replayed supervisor recalculates remaining work; keep this unit's original allocation.
            if allocated is None:
                allocated = unit_limit
                db.execute("UPDATE research_units SET allocated=? WHERE id=?", (allocated, unit))
            allowed = min(allowed, max(0, allocated - local_used))
            db.execute("UPDATE research_units SET used=used+? WHERE id=?", (allowed, unit))
        db.execute("UPDATE budget SET used=used+? WHERE id=1", (allowed,))
        return allowed


def remaining_queries(config):
    """Report the current phase's available logical queries without charging them."""
    settings = Configuration.from_runnable_config(config)
    limit = settings.max_search_queries
    if (config or {}).get("configurable", {}).get("research_phase") == "initial" and settings.max_quality_revisions:
        limit -= min(settings.quality_search_reserve, max(0, limit - 1))
    database = task_directory(config) / "budget.sqlite"
    used = 0
    if database.exists():
        with sqlite3.connect(database, timeout=10) as db:
            if db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='budget'").fetchone():
                used = db.execute("SELECT used FROM budget WHERE id=1").fetchone()[0]
    return max(0, limit - used)


def charge_model_call(config):
    """Count physical model attempts, including retries, across all researchers."""
    settings = Configuration.from_runnable_config(config)
    with sqlite3.connect(task_directory(config) / "budget.sqlite", timeout=10) as db:
        db.execute("CREATE TABLE IF NOT EXISTS models (id INTEGER PRIMARY KEY CHECK(id=1), used INTEGER NOT NULL)")
        db.execute("INSERT OR IGNORE INTO models VALUES(1,0)")
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        used = db.execute("SELECT used FROM models WHERE id=1").fetchone()[0]
        if used >= settings.max_model_calls:
            raise ResearchExecutionError("Task model call budget exhausted")
        db.execute("UPDATE models SET used=used+1 WHERE id=1")


def retryable(error):
    """Retry transient service failures, but never authentication or schema errors."""
    status = getattr(error, "status_code", None)
    return isinstance(error, (TimeoutError, ConnectionError)) or status in {408, 429, 500, 502, 503, 504, 524} or type(error).__name__ in {"APIConnectionError", "APITimeoutError", "ConnectError", "ReadTimeout", "RemoteProtocolError", "ReadError"}


def retry_delay(error, attempt, maximum):
    """Honor provider backoff advice, bounded by configuration and the task deadline."""
    response = getattr(error, "response", None)
    advice = response.headers.get("retry-after") if response is not None else None
    body = getattr(error, "body", None)
    if advice is None and isinstance(body, dict):
        advice = body.get("retry_after")
    if advice is not None:
        try:
            delay = float(advice)
        except (TypeError, ValueError):
            try:
                delay = parsedate_to_datetime(str(advice)).timestamp() - time.time()
            except (TypeError, ValueError, OverflowError):
                delay = 0
        if delay > 0:
            return min(delay, maximum)
    return min(2 ** (attempt - 1), maximum)


async def bounded_call(operation, config, stage, *, attempts=None, timeout=None):
    """Apply one retry policy with a wall deadline to every attempt."""
    settings = Configuration.from_runnable_config(config)
    # Standalone model checks may not run inside a graph or have a thread ID.
    values = (config or {}).get("configurable", {})
    if not (values.get("research_execution_id") or values.get("thread_id")):
        config = {**(config or {}), "configurable": {**values, "research_execution_id": uuid4().hex}}
    limit = attempts or settings.max_structured_output_retries
    deadline = timeout or settings.model_call_timeout_seconds
    for attempt in range(1, limit + 1):
        started = time.monotonic()
        try:
            return await asyncio.wait_for(operation(), timeout=deadline)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            status = getattr(error, "status_code", None)
            details = {"stage": stage, "attempt": attempt, "error_type": type(error).__name__, "http_status": status, "elapsed_seconds": round(time.monotonic() - started, 3)}
            await asyncio.to_thread(persist_artifact, config, "failure", f"{stage}-{time.time_ns()}", details)
            if attempt == limit or not retryable(error):
                suffix = f" (HTTP {status})" if status else ""
                raise ResearchExecutionError(f"{stage} failed after {attempt} attempt(s): {type(error).__name__}{suffix}") from error
            delay = retry_delay(error, attempt, settings.max_retry_delay_seconds)
            await asyncio.to_thread(persist_artifact, config, "retry", f"{stage}-{time.time_ns()}", {"stage": stage, "attempt": attempt, "delay_seconds": delay})
            await asyncio.sleep(delay)


async def invoke_model(model, messages, config, stage, **limits):
    """Invoke a model using the common deadline and retry policy."""
    settings = Configuration.from_runnable_config(config)
    streaming = settings.stream_long_generations and stage in {"compress_research", "final_report_generation"}
    model_name = settings.compression_model if stage == "compress_research" else settings.final_report_model
    streaming = streaming and model_name.startswith("openai:")
    if streaming:
        from open_deep_research.streaming import read_completed, receive_generation
        completed = await read_completed(model, messages, config, stage)
        if completed is not None:
            return completed
    async def call():
        values = (config or {}).get("configurable", {})
        if values.get("research_execution_id") or values.get("thread_id"):
            await asyncio.to_thread(charge_model_call, config)
        if streaming:
            return await receive_generation(model, messages, config, stage)
        return await model.ainvoke(messages)
    if streaming:
        limits = {**limits, "timeout": settings.stream_total_timeout_seconds + 5}
    return await bounded_call(call, config, stage, **limits)


def compression_evidence(messages, max_chars):
    """Bound compression input while retaining source URLs separately from excerpts."""
    # Tool evidence is sufficient for compression; omit repeated instructions and plans.
    documents = []
    for message in messages:
        if getattr(message, "type", None) == "tool" and message.content and getattr(message, "name", None) not in {"think_tool", "ResearchComplete"}:
            # Divide multi-source search responses so one early source cannot monopolize excerpts.
            documents.extend(part for part in re.split(r"(?=--- SOURCE \d+:)", str(message.content)) if part.strip())
    if not documents:
        documents = [str(m.content) for m in messages if getattr(m, "type", None) == "ai" and m.content]
    text = "\n\n".join(documents)
    urls = list(dict.fromkeys(re.findall(r"https?://[^\s<>\]\)]+", text)))
    references = "\n".join(urls)
    # Keep at least half the budget for excerpts even if the source list is huge.
    references = references[:max_chars // 2]
    available = max(0, max_chars - len(references) - 24)
    share = available // max(1, len(documents))
    excerpts = "\n\n".join(document[:max(0, share - 2)] for document in documents)
    return ("Sources:\n" + references + "\n\nEvidence:\n" + excerpts)[:max_chars]


def bounded_history(messages, max_chars):
    """Limit provider context without changing the durable transcript or tool protocol."""
    fixed = sum(len(json.dumps(getattr(m, "tool_calls", []), ensure_ascii=False)) for m in messages)
    if fixed >= max_chars:
        raise ResearchExecutionError("Tool-call arguments exceed supervisor input budget")
    contents = [str(m.content) for m in messages]
    if sum(map(len, contents)) + fixed <= max_chars:
        return list(messages)
    remaining = max_chars - fixed
    lengths = [0] * len(messages)
    pending = set(range(len(messages)))
    # Water-fill: short instructions keep all their space; long research results share the rest.
    while pending and remaining > 0:
        share = max(1, remaining // len(pending))
        for index in sorted(pending):
            extra = min(share, len(contents[index]) - lengths[index], remaining)
            lengths[index] += extra
            remaining -= extra
            if lengths[index] == len(contents[index]):
                pending.remove(index)
    result = []
    for message, text, limit in zip(messages, contents, lengths):
        if len(text) > limit:
            marker = "\n[Excerpt truncated; full evidence retained on disk]\n"
            if limit > len(marker):
                room = limit - len(marker)
                text = text[:room * 3 // 4] + marker + text[-(room - room * 3 // 4):]
            else:
                text = text[:limit]
        result.append(message.model_copy(update={"content": text}))
    return result


def close_pending_tool_calls(messages):
    """Repair interrupted phase handoffs without fabricating research observations."""
    from langchain_core.messages import ToolMessage
    output = []
    pending = {}

    def acknowledge():
        for identity, call in pending.items():
            text = "Research phase completion acknowledged." if call["name"] == "ResearchComplete" else "This call was not executed before the phase ended; no research result is available from it."
            output.append(ToolMessage(content=text, tool_call_id=identity, name=call["name"]))
        pending.clear()

    for message in messages:
        if message.type != "tool":
            acknowledge()
        output.append(message)
        for call in getattr(message, "tool_calls", []):
            pending[call["id"]] = call
        if message.type == "tool":
            pending.pop(message.tool_call_id, None)
    acknowledge()
    return output
