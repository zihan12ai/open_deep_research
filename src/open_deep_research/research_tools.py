"""Research-specific reading and note tools backed by common artifact storage."""

import asyncio
import json
import re
from urllib.parse import urlparse

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from tavily import AsyncTavilyClient

from open_deep_research.configuration import Configuration
from open_deep_research.execution import bounded_call, persist_artifact, task_directory


def source_records(config):
    """Return original search/reading sources; never count model-invented URLs."""
    records = {}
    for pattern in ["search-*.json", "reading-*.json"]:
        for path in task_directory(config).glob(pattern):
            document = json.loads(path.read_text(encoding="utf-8"))
            for item in document.get("results", []):
                if item.get("url"):
                    key = item["url"].rstrip("/")
                    records[key] = {**records.get(key, {}), **item}
    return records


def evidence_context(config, max_chars, urls=None):
    """Share bounded source excerpts with writer/reviewer, preserving their provenance."""
    records = source_records(config)
    if urls is not None:
        wanted = {url.rstrip("/.,;") for url in urls}
        records = {url: item for url, item in records.items() if url in wanted}
    ordered = sorted(records.items(), key=lambda pair: ("/issues/" in pair[0] or "/discussions/" in pair[0], pair[0]))
    if not ordered:
        return "No retrieved source excerpts available."
    share = max_chars // len(ordered)
    documents = []
    for url, item in ordered:
        header = f"URL: {url}\nTitle: {item.get('title', '')}\n"
        excerpt_budget = max(0, share - len(header) - 4)
        focused = str(item.get("content") or "")
        raw = str(item.get("raw_content") or "")
        # Search snippets are query-focused; accompany them with source-body windows.
        snippets = focused[:excerpt_budget // 2]
        windows = [raw[index:index + 800] for index in range(0, min(len(raw), 60000), 800)]
        terms = ("tool", "command", "architect", "plan", "context", "history", "edit", "agent", "sandbox", "repository")
        windows.sort(key=lambda chunk: -sum(len(re.findall(term, chunk, re.IGNORECASE)) for term in terms))
        body = "\n".join(windows)[:max(0, excerpt_budget - len(snippets) - 1)]
        documents.append(header + snippets + "\n" + body)
    return "\n\n".join(documents)[:max_chars]


def saved_notes_context(config, max_chars, urls=None):
    """Expose saved findings without treating researcher summaries as primary evidence."""
    sources = source_records(config)
    wanted = {url.rstrip("/.,;") for url in urls} if urls is not None else None
    notes = []
    for path in sorted(task_directory(config).glob("note-*.json")):
        note = json.loads(path.read_text(encoding="utf-8"))
        references = {url.rstrip("/") for url in note.get("source_urls", [])}
        if not references or not references <= sources.keys():
            continue
        if wanted is not None and not references & wanted:
            continue
        notes.append("Sources: " + " ".join(sorted(references)) + "\nFinding: " + str(note.get("content", "")))
    share = max_chars // max(1, len(notes))
    return "\n\n".join(note[:max(0, share - 2)] for note in notes)[:max_chars]


@tool
async def read_url(url: str, config: RunnableConfig) -> str:
    """Read a specific URL found by search. Prefer current official documentation over issues."""
    from open_deep_research.utils import get_tavily_api_key
    if urlparse(url).scheme not in {"http", "https"}:
        return "Only HTTP(S) source URLs can be read."
    records = await asyncio.to_thread(source_records, config)
    if url.rstrip("/") not in records:
        return "Search for this source first; the URL must occur in actual search results."
    settings = Configuration.from_runnable_config(config)
    client = AsyncTavilyClient(api_key=get_tavily_api_key(config))
    result = await bounded_call(lambda: client.extract(urls=[url]), config, "read_url", timeout=settings.tool_call_timeout_seconds)
    await asyncio.to_thread(persist_artifact, config, "reading", url, result)
    documents = result.get("results", [])
    if not documents:
        return "Source extraction returned no readable content. Use another source."
    return f"URL: {url}\n" + str(documents[0].get("raw_content", ""))[:settings.max_content_length]


@tool
async def save_note(note_id: str, content: str, source_urls: list[str], config: RunnableConfig) -> str:
    """Save an intermediate finding with actual source URLs under a stable note ID."""
    sources = await asyncio.to_thread(source_records, config)
    if not source_urls:
        return "Cite at least one actual source URL before saving a finding."
    unknown = [url for url in source_urls if url.rstrip("/") not in sources]
    if unknown:
        return "Cannot save unsupported references. Cite URLs returned by search or reading."
    await asyncio.to_thread(persist_artifact, config, "note", note_id, {"content": content, "source_urls": source_urls})
    # Compression reads tool observations, not the preceding tool-call arguments.
    return "Research note saved (researcher summary; verify against source text):\n" + json.dumps({"content": content, "source_urls": source_urls}, ensure_ascii=False)
