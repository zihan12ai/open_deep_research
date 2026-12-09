"""Research-specific reading and note tools backed by common artifact storage."""

import asyncio
import json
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
    unknown = [url for url in source_urls if url.rstrip("/") not in sources]
    if unknown:
        return "Cannot save unsupported references. Cite URLs returned by search or reading."
    await asyncio.to_thread(persist_artifact, config, "note", note_id, {"content": content, "source_urls": source_urls})
    return "Research note saved."
