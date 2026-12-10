"""True subprocess kill/resume and operational acceptance tests."""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from open_deep_research.runtime import TaskStore, run_task, task_lock
from open_deep_research.execution import ResearchExecutionError, charge_model_call


def start(root, task_id, mode):
    return subprocess.Popen(
        [sys.executable, "-X", "utf8", "-m", "tests.durable_worker", str(root), task_id, mode],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env={**os.environ, "OPENAI_API_KEY": "test-placeholder", "GET_API_KEYS_FROM_CONFIG": "false", "LANGSMITH_TRACING": "false"},
    )


def collect(worker):
    try:
        out, err = worker.communicate(timeout=90)
    except subprocess.TimeoutExpired:
        worker.kill()
        worker.communicate(timeout=10)
        raise
    assert worker.returncode == 0, (out.decode(), err.decode())
    return json.loads(out.decode().splitlines()[-1])


def test_killed_process_resumes_nested_research_without_searching_again(tmp_path):
    store = TaskStore(tmp_path)
    task_id = store.create("Compare two coding agents", {"task_timeout_seconds": 300})
    worker = start(tmp_path, task_id, "kill")
    try:
        deadline = time.monotonic() + 35
        while not (tmp_path / "at-compression").exists():
            if worker.poll() is not None:
                collect(worker)
                pytest.fail("Worker exited before compression")
            assert time.monotonic() < deadline, "Worker never reached nested compression"
            time.sleep(0.1)
        assert store.get(task_id)["status"] == "running"
        with pytest.raises(RuntimeError, match="already running"):
            with task_lock(store.directory(task_id) / "worker.lock"):
                pass
        worker.kill()
        worker.communicate(timeout=10)
        assert store.get(task_id)["status"] == "interrupted"
        assert list(store.directory(task_id).glob("search-*.json"))
        assert collect(start(tmp_path, task_id, "resume"))["status"] == "completed"
        assert (tmp_path / "search-count").read_text().count("\n") == 1
        assert (tmp_path / "brief-count").read_text().count("\n") == 1
        assert (store.directory(task_id) / "report.md").exists()
        assert list(store.directory(task_id).glob("quality-*.json"))
        # Re-running a completed task is a no-op.
        assert collect(start(tmp_path, task_id, "resume"))["status"] == "completed"
        assert (tmp_path / "search-count").read_text().count("\n") == 1
        events = store.events(task_id)
        assert sum(e["kind"] == "worker_started" for e in events) == 2
        assert any(e["kind"] == "on_tool_start" for e in events)
        assert events[-1]["kind"] == "finished"
    finally:
        if worker.poll() is None:
            worker.kill()
            worker.communicate(timeout=10)


@pytest.mark.parametrize("mode,expected", [("fail", "failed"), ("partial", "partial")])
def test_failure_or_inadequate_quality_is_not_completed(tmp_path, mode, expected):
    store = TaskStore(tmp_path)
    task_id = store.create("Compare agents")
    assert collect(start(tmp_path, task_id, mode))["status"] == expected
    assert list(store.directory(task_id).glob("search-*.json"))
    if mode == "fail":
        assert "Injected compression failure" in store.get(task_id)["error"]
        assert not (store.directory(task_id) / "report.md").exists()
        assert collect(start(tmp_path, task_id, "resume"))["status"] == "completed"
        assert (tmp_path / "search-count").read_text().count("\n") == 1


def test_model_attempt_budget_is_persistent(tmp_path):
    config = {"configurable": {"research_execution_id": "budget", "artifacts_dir": str(tmp_path), "max_model_calls": 1}}
    charge_model_call(config)
    with pytest.raises(ResearchExecutionError, match="budget exhausted"):
        charge_model_call(config)


def test_task_time_limit_is_enforced(tmp_path):
    from langgraph.graph import StateGraph, START, END
    from typing_extensions import TypedDict

    class State(TypedDict):
        messages: list

    async def hangs(state):
        await asyncio.sleep(10)
        return {}

    builder = StateGraph(State)
    builder.add_node("hangs", hangs)
    builder.add_edge(START, "hangs")
    builder.add_edge("hangs", END)
    store = TaskStore(tmp_path)
    task_id = store.create("long task", {"task_timeout_seconds": 0.05})
    result = asyncio.run(run_task(store, task_id, builder=builder))
    assert result["status"] == "failed"
    assert "TimeoutError" in result["error"]
    assert result["elapsed"] < 2


def test_task_settings_reject_secret_fields_and_do_not_persist_env_key(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-secret-should-never-persist")
    store = TaskStore(tmp_path)
    with pytest.raises(ValueError, match="Unknown task settings"):
        store.create("task", {"apiKeys": {"OPENAI_API_KEY": "secret"}})
    task_id = store.create("task")
    assert "test-secret-should-never-persist" not in json.dumps(store.get(task_id))


def test_resume_keeps_frozen_task_limits(tmp_path, monkeypatch):
    from open_deep_research.configuration import Configuration, frozen_task_settings
    store = TaskStore(tmp_path)
    monkeypatch.setenv("MAX_SEARCH_QUERIES", "4")
    task_id = store.create("task", {"max_search_queries": 7})
    saved = store.get(task_id)["settings"]
    assert saved["max_search_queries"] == 7
    monkeypatch.setenv("MAX_SEARCH_QUERIES", "99")
    token = frozen_task_settings.set(saved)
    try:
        assert Configuration.from_runnable_config({}).max_search_queries == saved["max_search_queries"]
    finally:
        frozen_task_settings.reset(token)


def test_quality_feedback_completes_one_supplementary_research_round(tmp_path):
    store = TaskStore(tmp_path)
    task_id = store.create("Compare agents", {"max_search_queries": 4})
    result = collect(start(tmp_path, task_id, "revision"))
    assert result["status"] == "completed"
    events = store.events(task_id)
    assert sum(e["kind"] == "on_chain_start" and e["payload"].get("name") == "review_report" for e in events) == 2
    assert sum(e["kind"] == "on_chain_start" and e["payload"].get("name") == "research_supervisor" for e in events) == 2
