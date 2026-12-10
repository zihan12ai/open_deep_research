"""Fault injection for execution deadlines, evidence retention and shared budgets."""

import asyncio
import importlib
import json
from pathlib import Path
import subprocess
import sys
import os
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


def test_initial_phase_reserves_queries_and_research_units_share_fairly(config):
    config["configurable"].update({"max_search_queries": 8, "quality_search_reserve": 2, "research_phase": "initial"})
    first = {"configurable": {**config["configurable"], "research_unit_id": "first", "research_unit_query_limit": 3}}
    second = {"configurable": {**config["configurable"], "research_unit_id": "second", "research_unit_query_limit": 3}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        slots = list(pool.map(lambda c: reserve_search_queries(c, 8), [first, second]))
    assert slots == [3, 3]
    assert reserve_search_queries(first, 1) == 0
    assert reserve_search_queries(config, 10) == 0
    supplementary = {"configurable": {**config["configurable"], "research_phase": "supplementary"}}
    assert reserve_search_queries(supplementary, 10) == 2
    assert reserve_search_queries(supplementary, 1) == 0


def test_reserve_does_not_eliminate_initial_query_for_small_budgets(config):
    config["configurable"].update({"max_search_queries": 1, "quality_search_reserve": 20, "research_phase": "initial"})
    assert reserve_search_queries(config, 4) == 1
    assert reserve_search_queries(config, 1) == 0


def test_no_queries_are_reserved_when_supplementary_research_is_disabled(config):
    config["configurable"].update({"research_phase": "initial", "max_quality_revisions": 0})
    assert reserve_search_queries(config, 10) == 4


def test_retry_delay_honors_header_and_provider_body(monkeypatch):
    from types import SimpleNamespace
    from open_deep_research.execution import retry_delay
    error = SimpleNamespace(response=SimpleNamespace(headers={"retry-after": "60"}), body={"retry_after": 4})
    assert retry_delay(error, 1, 120) == 60
    assert retry_delay(error, 1, 30) == 30
    error.response = None
    assert retry_delay(error, 1, 120) == 4
    error.body = {}
    assert retry_delay(error, 2, 120) == 2
    monkeypatch.setattr("open_deep_research.execution.time.time", lambda: 0)
    error.response = SimpleNamespace(headers={"retry-after": "Thu, 01 Jan 1970 00:01:00 GMT"})
    assert retry_delay(error, 1, 120) == 60


def test_retry_backoff_is_recorded_and_can_be_cancelled(config, monkeypatch):
    from types import SimpleNamespace
    import open_deep_research.execution as execution

    class Unavailable(Exception):
        status_code = 502
        response = SimpleNamespace(headers={"retry-after": "60"})

    async def fail():
        raise Unavailable()

    delays = []

    async def pause(delay):
        delays.append(delay)
        raise asyncio.CancelledError()

    monkeypatch.setattr(execution.asyncio, "sleep", pause)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(execution.bounded_call(fail, config, "supervisor"))
    assert delays == [60]
    records = list(task_directory(config).glob("retry-*.json"))
    assert json.loads(records[0].read_text())["delay_seconds"] == 60


def test_research_unit_keeps_original_query_allocation_on_replay(config):
    config["configurable"].update({"max_search_queries": 8, "research_phase": "initial", "research_unit_id": "stable-unit", "research_unit_query_limit": 3})
    assert reserve_search_queries(config, 1) == 1
    replayed = {"configurable": {**config["configurable"], "research_unit_query_limit": 1}}
    assert reserve_search_queries(replayed, 4) == 2
    assert reserve_search_queries(replayed, 1) == 0


def test_large_supervisor_history_is_bounded_without_breaking_tool_messages():
    from langchain_core.messages import HumanMessage, SystemMessage
    from open_deep_research.execution import bounded_history
    messages = [
        SystemMessage(content="Research manager instructions"),
        AIMessage(content="", tool_calls=[{"id": "one", "name": "ConductResearch", "args": {"research_topic": "Aider"}}]),
        ToolMessage(content="Evidence start " + "a" * 80000 + " Evidence end", tool_call_id="one", name="ConductResearch"),
        HumanMessage(content="Find current official evidence for the missing tool mechanism."),
    ]
    bounded = bounded_history(messages, 4000)
    assert sum(len(m.content) + len(json.dumps(getattr(m, "tool_calls", []))) for m in bounded) <= 4000
    assert bounded[2].tool_call_id == bounded[1].tool_calls[0]["id"]
    assert bounded[0].content == messages[0].content
    assert bounded[-1].content == messages[-1].content
    assert "Evidence start" in bounded[2].content and "Evidence end" in bounded[2].content
    assert len(messages[2].content) > 80000


def test_quality_handoff_closes_completion_call_before_new_user_message():
    from langchain_core.messages import HumanMessage
    from open_deep_research.execution import close_pending_tool_calls
    original = [
        AIMessage(content="", tool_calls=[{"name": "ResearchComplete", "args": {}, "id": "done"}]),
        HumanMessage(content="Investigate the missing tool evidence."),
    ]
    fixed = close_pending_tool_calls(original)
    assert fixed[1].type == "tool" and fixed[1].tool_call_id == "done"
    assert fixed[2] == original[1]
    assert len(original) == 2
    assert close_pending_tool_calls(fixed) == fixed


def test_missing_research_call_is_not_repaired_with_invented_findings():
    from open_deep_research.execution import close_pending_tool_calls
    fixed = close_pending_tool_calls([AIMessage(content="", tool_calls=[
        {"name": "ConductResearch", "args": {"research_topic": "Aider"}, "id": "not-run"},
    ])])
    assert "not executed" in fixed[-1].content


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


def test_summary_transient_timeout_uses_labeled_excerpt(config, monkeypatch):
    class SlowModel:
        async def ainvoke(self, messages):
            await asyncio.sleep(10)

    config["configurable"]["summary_timeout_seconds"] = 0.02
    result = asyncio.run(utils.summarize_webpage(SlowModel(), "Original source evidence", config))
    assert "unverified source excerpt" in result
    assert "Original source evidence" in result
    assert list(task_directory(config).glob("failure-*.json"))


def test_saved_search_is_reused_after_failed_summary(config, monkeypatch):
    persist_artifact(config, "search", "cached", {"query": "cached", "results": [{"title": "Docs", "url": "https://example.org", "content": "Evidence"}]})
    dispatched = []

    async def search(queries, **kwargs):
        dispatched.extend(queries)
        return []

    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    monkeypatch.setattr(utils, "tavily_search_async", search)
    result = asyncio.run(utils.tavily_search.ainvoke({"queries": ["cached"]}, config))
    assert not dispatched
    assert "https://example.org" in result
    assert reserve_search_queries(config, 4) == 4


def test_provider_query_rewriting_does_not_repeat_paid_search_on_replay(config, monkeypatch):
    requested = "site:official.example tool commands"
    calls = []

    class Client:
        def __init__(self, **kwargs):
            pass

        async def search(self, query, **kwargs):
            calls.append(query)
            return {"query": "tool commands", "results": [{"title": "Commands", "url": "https://official.example/docs", "content": "Details"}]}

    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    monkeypatch.setattr(utils, "AsyncTavilyClient", Client)
    first = asyncio.run(utils.tavily_search.ainvoke({"queries": [requested]}, config))
    # Emulate an older artifact whose response query was saved without the request.
    path = next(task_directory(config).glob("search-*.json"))
    document = json.loads(path.read_text())
    assert document["query"] == requested and document["provider_query"] == "tool commands"
    document["query"] = document["provider_query"]
    path.write_text(json.dumps(document))
    replay = asyncio.run(utils.tavily_search.ainvoke({"queries": [requested]}, config))
    assert first == replay
    assert calls == [requested]
    assert reserve_search_queries(config, 4) == 3


def test_supervisor_queues_every_topic_with_bounded_concurrency(config, monkeypatch):
    state = {
        "research_execution_id": "test-run", "research_brief": "Compare agents", "research_iterations": 1,
        "supervisor_messages": [AIMessage(content="", tool_calls=[
            {"name": "ConductResearch", "args": {"research_topic": topic}, "id": topic}
            for topic in ["Aider", "OpenHands", "third topic"]
        ])],
    }
    config["configurable"]["max_concurrent_research_units"] = 1
    active = 0
    highest = 0
    completed = []

    class Researcher:
        async def ainvoke(self, state, config):
            nonlocal active, highest
            active += 1
            highest = max(highest, active)
            await asyncio.sleep(0.01)
            completed.append(state["research_topic"])
            active -= 1
            return {"compressed_research": "Findings", "raw_notes": ["Evidence"]}

    monkeypatch.setattr(graph, "researcher_subgraph", Researcher())
    result = asyncio.run(graph.supervisor_tools(state, config))
    assert highest == 1
    assert completed == ["Aider", "OpenHands", "third topic"]
    assert len(result.update["supervisor_messages"]) == 3


@pytest.mark.skipif(os.name != "nt", reason="Windows file sharing semantics")
def test_atomic_evidence_replace_retries_short_windows_sharing_conflict(config, monkeypatch):
    import open_deep_research.execution as execution
    original = execution.os.replace
    calls = []

    def sharing_conflict(source, destination):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError("File temporarily open by reader")
        original(source, destination)

    monkeypatch.setattr(execution.os, "replace", sharing_conflict)
    path = persist_artifact(config, "notes", "one", {"evidence": "kept"})
    assert len(calls) == 3
    assert json.loads(Path(path).read_text())["evidence"] == "kept"
    assert not list(task_directory(config).glob("*.tmp"))


def test_artifact_identity_is_path_safe_and_redacts_keys(config, monkeypatch):
    monkeypatch.setenv("TEST_API_KEY", "sensitive-test-secret")
    unsafe = {"configurable": {**config["configurable"], "research_execution_id": "../../outside"}}
    path = persist_artifact(unsafe, "search", "../../query", {"error": "sensitive-test-secret"})
    assert "sensitive-test-secret" not in Path(path).read_text()
    assert "[REDACTED]" in Path(path).read_text()
    assert "outside" not in path
