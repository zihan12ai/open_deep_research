"""Receive long generations with separate idle/total deadlines and durable drafts."""

import asyncio
import hashlib
import json
import time
from contextlib import suppress

from langchain_core.messages import message_chunk_to_message, messages_from_dict, messages_to_dict

from open_deep_research.configuration import Configuration
from open_deep_research.execution import ResearchExecutionError, persist_artifact, task_directory


class StreamInterrupted(ConnectionError):
    """A stream ended without a valid model completion; partial text is not a report."""


def call_identity(model, messages, stage):
    """Include prompt and non-secret model configuration in the result cache identity."""
    defaults = getattr(model, "_default_config", {})
    options = {key: defaults.get(key) for key in ["model", "max_tokens", "base_url"]}
    # Direct BaseChatModel instances are useful in providers/tests as well as the
    # project's configurable wrapper. Avoid cache hits across different backends.
    options["class"] = type(model).__module__ + "." + type(model).__qualname__
    if not defaults and hasattr(model, "model_name"):
        options["model"] = model.model_name
        options["base_url"] = getattr(model, "openai_api_base", None)
        options["max_tokens"] = getattr(model, "max_tokens", None)
    payload = {"stage": stage, "messages": messages_to_dict(messages), "options": options}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


async def read_completed(model, messages, config, stage):
    """Reuse only an explicitly completed generation whose full input matches."""
    identity = call_identity(model, messages, stage)
    name = hashlib.sha256(f"generation:{identity}".encode()).hexdigest()
    path = task_directory(config) / f"generation-{name}.json"
    if path.exists():
        document = json.loads(await asyncio.to_thread(path.read_text, encoding="utf-8"))
        if document.get("complete"):
            return messages_from_dict([document["message"]])[0]
    return None


async def receive_generation(model, messages, config, stage):
    """Count incoming chunks as liveness; require a terminal finish marker for success."""
    settings = Configuration.from_runnable_config(config)
    identity = call_identity(model, messages, stage)
    stream = model.astream(messages)
    aggregate = None
    started = time.monotonic()
    persisted = started
    chunks = 0
    first_chunk = None
    finish = None
    async def snapshot(complete=False):
        await asyncio.to_thread(persist_artifact, config, "generation", identity, {
            "stage": stage, "complete": complete, "chunks": chunks,
            "first_chunk_seconds": first_chunk,
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "finish_reason": finish,
            "message": messages_to_dict([message_chunk_to_message(aggregate)])[0] if aggregate is not None else None,
        })

    try:
        while True:
            remaining = settings.stream_total_timeout_seconds - (time.monotonic() - started)
            if remaining <= 0:
                raise TimeoutError("Stream total deadline exceeded")
            try:
                # Await in this task instead of creating a task per token. Nested wait_for
                # cancellation can race a ready token and delay shutdown on Python 3.11.
                async with asyncio.timeout(min(settings.stream_idle_timeout_seconds, remaining)):
                    chunk = await anext(stream)
            except StopAsyncIteration:
                break
            chunks += 1
            if first_chunk is None:
                first_chunk = round(time.monotonic() - started, 3)
            finish = chunk.response_metadata.get("finish_reason") or finish
            aggregate = chunk if aggregate is None else aggregate + chunk
            if chunks == 1 or time.monotonic() - persisted >= 2:
                await snapshot()
                persisted = time.monotonic()
        if aggregate is None or not aggregate.content:
            raise StreamInterrupted("Generation returned no content")
        # OpenAI-compatible endpoints signal a full answer with finish_reason=stop.
        # Length truncation and abrupt EOF must never be published as finished reports.
        if finish == "length":
            raise ResearchExecutionError("Generation reached its output limit; refusing to publish truncated content")
        if finish != "stop":
            raise StreamInterrupted(f"Generation did not finish normally (finish_reason={finish})")
        await snapshot(complete=True)
        return message_chunk_to_message(aggregate)
    except BaseException:
        await snapshot()
        raise
    finally:
        with suppress(Exception):
            async with asyncio.timeout(5):
                await stream.aclose()
