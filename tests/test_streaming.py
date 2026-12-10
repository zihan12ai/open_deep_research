"""Inject delayed, stalled and broken streams without real model credentials."""

import asyncio
import json

import pytest
from langchain_core.messages import AIMessageChunk, HumanMessage

from open_deep_research.execution import ResearchExecutionError, invoke_model, task_directory


@pytest.fixture
def config(tmp_path):
    return {"configurable": {
        "research_execution_id": "streams", "artifacts_dir": str(tmp_path),
        "model_call_timeout_seconds": 0.01,
        "stream_idle_timeout_seconds": 0.3,
        "stream_total_timeout_seconds": 2,
        "max_structured_output_retries": 1,
    }}


class StreamModel:
    def __init__(self, mode="healthy"):
        self.mode = mode
        self.calls = 0
        self.closed = 0

    async def astream(self, messages):
        self.calls += 1
        try:
            yield AIMessageChunk(content="First ")
            if self.mode == "stalled":
                await asyncio.sleep(10)
            if self.mode == "broken":
                return
            for _ in range(4):
                await asyncio.sleep(0.02)
                yield AIMessageChunk(content="evidence ")
            yield AIMessageChunk(content="", response_metadata={"finish_reason": "length" if self.mode == "truncated" else "stop"})
        finally:
            self.closed += 1


def generation(config):
    files = list(task_directory(config).glob("generation-*.json"))
    assert len(files) == 1
    return json.loads(files[0].read_text())


def test_progressing_stream_survives_short_nonstream_call_deadline(config):
    model = StreamModel()
    result = asyncio.run(invoke_model(model, [HumanMessage(content="Report")], config, "final_report_generation"))
    assert result.content == "First " + "evidence " * 4
    assert model.closed == 1
    assert generation(config)["complete"]
    assert generation(config)["elapsed_seconds"] > 0.01


@pytest.mark.parametrize("mode", ["stalled", "broken", "truncated"])
def test_unfinished_stream_never_becomes_a_complete_report(config, mode):
    if mode == "stalled":
        config["configurable"]["stream_idle_timeout_seconds"] = 0.05
    model = StreamModel(mode)
    with pytest.raises(ResearchExecutionError):
        asyncio.run(invoke_model(model, [HumanMessage(content="Report")], config, "final_report_generation"))
    saved = generation(config)
    assert not saved["complete"]
    assert saved["message"]["data"]["content"].startswith("First")
    assert model.closed == 1


def test_total_stream_deadline_prevents_endless_progress(config):
    class Endless:
        async def astream(self, messages):
            while True:
                await asyncio.sleep(0.01)
                yield AIMessageChunk(content="x")

    config["configurable"]["stream_total_timeout_seconds"] = 0.07
    with pytest.raises(ResearchExecutionError):
        asyncio.run(invoke_model(Endless(), [HumanMessage(content="Report")], config, "final_report_generation"))
    assert not generation(config)["complete"]


def test_completed_generation_is_reused_after_reopening_task(config):
    model = StreamModel()
    messages = [HumanMessage(content="Report")]
    first = asyncio.run(invoke_model(model, messages, config, "final_report_generation"))
    second = asyncio.run(invoke_model(model, messages, config, "final_report_generation"))
    assert first.content == second.content
    assert model.calls == 1
    changed = asyncio.run(invoke_model(model, [HumanMessage(content="Different report")], config, "final_report_generation"))
    assert changed.content
    assert model.calls == 2


def test_broken_stream_retry_discards_partial_text_instead_of_concatenating(config):
    class Recovering(StreamModel):
        async def astream(self, messages):
            if self.calls == 0:
                self.calls += 1
                yield AIMessageChunk(content="Incomplete duplicate ")
                return
            async for part in super().astream(messages):
                yield part

    config["configurable"]["max_structured_output_retries"] = 2
    model = Recovering()
    result = asyncio.run(invoke_model(model, [HumanMessage(content="Report")], config, "final_report_generation"))
    assert "Incomplete" not in result.content
    assert model.calls == 2
    assert generation(config)["complete"]


def test_cancelling_a_stream_closes_it_and_preserves_only_a_draft(config):
    model = StreamModel("stalled")

    async def cancel():
        worker = asyncio.create_task(invoke_model(model, [HumanMessage(content="Report")], config, "final_report_generation"))
        for _ in range(100):
            if list(task_directory(config).glob("generation-*.json")):
                break
            await asyncio.sleep(0.01)
        worker.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(worker, timeout=1)

    asyncio.run(cancel())
    assert model.closed == 1
    assert not generation(config)["complete"]


def test_completion_cache_distinguishes_model_configuration(config):
    from open_deep_research.streaming import call_identity
    first = StreamModel()
    first._default_config = {"model": "openai:first", "max_tokens": 1000, "base_url": "https://one.example/v1"}
    second = StreamModel()
    second._default_config = {**first._default_config, "model": "openai:second"}
    messages = [HumanMessage(content="Same prompt")]
    assert call_identity(first, messages, "compress_research") != call_identity(second, messages, "compress_research")
    assert call_identity(first, messages, "compress_research") != call_identity(first, messages, "final_report_generation")
