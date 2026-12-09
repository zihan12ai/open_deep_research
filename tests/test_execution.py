"""Fault injection for execution deadlines, evidence retention and shared budgets."""

import asyncio
import importlib
import json
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from open_deep_research.execution import (
    ResearchExecutionError,
    bounded_call,
    compression_evidence,
    persist_artifact,
    reserve_search_queries,
    task_directory,
)
from open_deep_research import utils

graph = importlib.import_module("open_deep_research.deep_researcher")


@pytest.fixture
def config(tmp_path):
    return {"configurable": {
        "research_execution_id": "test-run",
        "artifacts_dir": str(tmp_path),
        "model_call_timeout_seconds": 0.03,
        "max_structured_output_retries": 2,
        "max_search_queries": 4,
    }}


def test_timeout_is_bounded_and_audited(config):
    calls = []

    async def hangs():
        calls.append(1)
        await asyncio.sleep(10)

    with pytest.raises(ResearchExecutionError, match="after 2 attempt"):
        asyncio.run(bounded_call(hangs, config, "compression"))
    assert len(calls) == 2
    failures = list(task_directory(config).glob("failure-*.json"))
    assert len(failures) == 2
    assert all(json.loads(p.read_text())["error_type"] == "TimeoutError" for p in failures)


def test_cancellation_propagates_without_retry(config):
    calls = []

    async def cancelled():
        calls.append(1)
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(bounded_call(cancelled, config, "compression"))
    assert len(calls) == 1
    assert not list(task_directory(config).glob("failure-*.json"))


def test_budget_is_shared_atomic_and_retained_across_connections(config):
    with ThreadPoolExecutor(max_workers=8) as pool:
        allowed = list(pool.map(lambda _: reserve_search_queries(config, 2), range(8)))
    assert sum(allowed) == 4
    assert reserve_search_queries(config, 1) == 0
    child = subprocess.run([
        sys.executable, "-c",
        "import json,sys; from open_deep_research.execution import reserve_search_queries; print(reserve_search_queries(json.loads(sys.argv[1]),1))",
        json.dumps(config),
    ], capture_output=True, text=True, timeout=15, check=True)
    assert child.stdout.strip() == "0"
    other = {"configurable": {**config["configurable"], "research_execution_id": "second-run"}}
    assert reserve_search_queries(other, 4) == 4


def test_search_batch_cannot_exceed_task_budget(config, monkeypatch):
    dispatched = []

    async def fake_search(queries, **kwargs):
        dispatched.extend(queries)
        return []

    monkeypatch.setattr(utils, "tavily_search_async", fake_search)
    # Return no results; client initialization still needs a placeholder key.
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    asyncio.run(utils.tavily_search.ainvoke({"queries": ["a", "b", "c"]}, config))
    asyncio.run(utils.tavily_search.ainvoke({"queries": ["d", "e", "f"]}, config))
    feedback = asyncio.run(utils.tavily_search.ainvoke({"queries": ["g"]}, config))
    assert dispatched == ["a", "b", "c", "d"]
    assert "budget exhausted" in feedback


def test_compression_bounds_input_without_mutating_messages():
    messages = [
        AIMessage(content="plan" * 10000),
        ToolMessage(content="URL: https://official.example/one\n" + "a" * 20000, tool_call_id="one"),
        ToolMessage(content="URL: https://official.example/two\n" + "b" * 20000, tool_call_id="two"),
    ]
    bounded = compression_evidence(messages, 2000)
    assert len(bounded) <= 2000
    assert "https://official.example/one" in bounded
    assert "https://official.example/two" in bounded
    assert "aaaa" in bounded and "bbbb" in bounded
    assert len(messages) == 3


def test_compression_failure_preserves_notes_and_fails(config, monkeypatch):
    async def failing_model(*args):
        raise ResearchExecutionError("compress_research failed")

    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    monkeypatch.setattr(graph, "invoke_model", failing_model)
    state = {"researcher_messages": [ToolMessage(content="Evidence https://official.example/docs", tool_call_id="one")]}
    with pytest.raises(ResearchExecutionError):
        asyncio.run(graph.compress_research(state, config))
    notes = list(task_directory(config).glob("notes-*.json"))
    assert "https://official.example/docs" in notes[0].read_text()
    assert len(state["researcher_messages"]) == 1
    assert not list(task_directory(config).glob("report-*.json"))


def test_search_evidence_is_saved_before_summary(config, monkeypatch):
    class Client:
        def __init__(self, **kwargs):
            pass

        async def search(self, query, **kwargs):
            return {"query": query, "results": [{"url": "https://example.org", "raw_content": "Evidence"}]}

    monkeypatch.setattr(utils, "AsyncTavilyClient", Client)
    results = asyncio.run(utils.tavily_search_async(["query"], config=config))
    assert results[0]["results"][0]["raw_content"] == "Evidence"
    files = list(task_directory(config).glob("search-*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text())["results"][0]["url"] == "https://example.org"


def test_one_failed_search_does_not_lose_successful_sibling_evidence(config, monkeypatch):
    class Client:
        def __init__(self, **kwargs):
            pass

        async def search(self, query, **kwargs):
            if query == "bad":
                raise ValueError("Invalid search request")
            await asyncio.sleep(0.01)
            return {"query": query, "results": [{"url": "https://example.org"}]}

    monkeypatch.setattr(utils, "AsyncTavilyClient", Client)
    with pytest.raises(ResearchExecutionError):
        asyncio.run(utils.tavily_search_async(["bad", "good"], config=config))
    files = list(task_directory(config).glob("search-*.json"))
    assert len(files) == 1
    assert json.loads(files[0].read_text())["query"] == "good"


def test_tool_deadline_fails_instead_of_returning_error_text(config):
    class SlowTool:
        name = "slow_tool"

        async def ainvoke(self, args, config):
            await asyncio.sleep(10)

    config["configurable"]["tool_call_timeout_seconds"] = 0.03
    with pytest.raises(ResearchExecutionError, match="slow_tool.*TimeoutError"):
        asyncio.run(graph.execute_tool_safely(SlowTool(), {}, config))
    assert list(task_directory(config).glob("failure-*.json"))


def test_artifact_identity_is_path_safe_and_redacts_keys(config, monkeypatch):
    monkeypatch.setenv("TEST_API_KEY", "sensitive-test-secret")
    unsafe = {"configurable": {**config["configurable"], "research_execution_id": "../../outside"}}
    path = persist_artifact(unsafe, "search", "../../query", {"error": "sensitive-test-secret"})
    assert "sensitive-test-secret" not in Path(path).read_text()
    assert "[REDACTED]" in Path(path).read_text()
    assert "outside" not in path
