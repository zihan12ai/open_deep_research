"""Verify source provenance, reading, notes and repeated tool calls."""

import asyncio
import importlib
import json

from open_deep_research.execution import persist_artifact, task_directory
from open_deep_research.research_tools import evidence_context, read_url, save_note, saved_notes_context


def config_for(tmp_path):
    return {"configurable": {"research_execution_id": "tools", "artifacts_dir": str(tmp_path)}}


def test_read_and_note_tools_require_actual_sources_and_save_results(tmp_path, monkeypatch):
    module = importlib.import_module("open_deep_research.research_tools")
    config = config_for(tmp_path)
    persist_artifact(config, "search", "query", {"results": [{"url": "https://official.example/docs", "title": "Architecture"}]})
    calls = []

    class Client:
        def __init__(self, **kwargs):
            pass

        async def extract(self, urls):
            calls.extend(urls)
            return {"results": [{"url": urls[0], "raw_content": "Official architecture details"}]}

    monkeypatch.setattr(module, "AsyncTavilyClient", Client)
    invalid = asyncio.run(read_url.ainvoke({"url": "https://unknown.example"}, config))
    assert "Search" in invalid and not calls
    result = asyncio.run(read_url.ainvoke({"url": "https://official.example/docs"}, config))
    assert "Official architecture" in result
    assert len(list(task_directory(config).glob("reading-*.json"))) == 1
    note = {"note_id": "architecture", "content": "Uses a tool loop", "source_urls": ["https://official.example/docs"]}
    asyncio.run(save_note.ainvoke(note, config))
    note["content"] = "Updated finding"
    asyncio.run(save_note.ainvoke(note, config))
    notes = list(task_directory(config).glob("note-*.json"))
    assert len(notes) == 1
    assert json.loads(notes[0].read_text())["content"] == "Updated finding"
    note["source_urls"] = ["https://invented.example"]
    assert "Cannot save" in asyncio.run(save_note.ainvoke(note, config))
    note["source_urls"] = []
    assert "at least one" in asyncio.run(save_note.ainvoke(note, config))


def test_saved_note_findings_reach_compression_and_bounded_writer_context(tmp_path):
    from langchain_core.messages import ToolMessage
    from open_deep_research.execution import compression_evidence
    config = config_for(tmp_path)
    url = "https://official.example/docs"
    persist_artifact(config, "search", "source", {"results": [{"url": url}]})
    observation = asyncio.run(save_note.ainvoke({"note_id": "mechanism", "content": "The selected file enters editing context. " * 80, "source_urls": [url]}, config))
    compressed_input = compression_evidence([ToolMessage(content=observation, tool_call_id="saved")], 1000)
    assert "selected file enters editing context" in compressed_input
    persist_artifact(config, "note", "invalid", {"content": "Invented finding", "source_urls": ["https://invented.example"]})
    context = saved_notes_context(config, 400)
    assert len(context) <= 400
    assert "selected file enters editing context" in context and url in context
    assert "Invented finding" not in context
    assert not saved_notes_context(config, 400, {"https://different.example"})


def test_replayed_completed_tool_call_does_not_repeat_side_effect(tmp_path):
    graph = importlib.import_module("open_deep_research.deep_researcher")
    config = config_for(tmp_path)
    calls = []

    class Tool:
        name = "save_something"

        async def ainvoke(self, args, config):
            calls.append(args)
            return "saved"

    assert asyncio.run(graph.execute_tool_safely(Tool(), {"a": 1}, config, "stable-call")) == "saved"
    assert asyncio.run(graph.execute_tool_safely(Tool(), {"a": 1}, config, "stable-call")) == "saved"
    assert len(calls) == 1
    first = {"configurable": {**config["configurable"], "checkpoint_ns": "researcher-one"}}
    second = {"configurable": {**config["configurable"], "checkpoint_ns": "researcher-two"}}
    asyncio.run(graph.execute_tool_safely(Tool(), {"a": 1}, first, "same-provider-id"))
    asyncio.run(graph.execute_tool_safely(Tool(), {"a": 2}, second, "same-provider-id"))
    assert len(calls) == 3


def test_quality_gate_rejects_invented_urls_even_if_model_approves(tmp_path, monkeypatch):
    module = importlib.import_module("open_deep_research.quality")
    config = config_for(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    persist_artifact(config, "search", "query", {"results": [{"url": "https://official.example/docs", "title": "Architecture"}]})

    async def review(*args):
        return module.ReportReview(answers_question=True, evidence_sufficient=True, gaps=[])

    monkeypatch.setattr(module, "invoke_model", review)
    result = asyncio.run(module.review_report({
        "research_execution_id": "tools", "final_report": "See https://invented.example and https://official.example/docs",
    }, config))
    assert not result.update["quality"]["passed"]
    assert result.update["quality"]["unsupported_urls"] == ["https://invented.example"]


def test_quality_gate_requests_only_bounded_additional_research(tmp_path, monkeypatch):
    module = importlib.import_module("open_deep_research.quality")
    from open_deep_research.execution import reserve_search_queries
    config = config_for(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    reserve_search_queries(config, 1)

    async def review(*args):
        return module.ReportReview(answers_question=False, evidence_sufficient=False, gaps=["Missing official architecture sources"])

    monkeypatch.setattr(module, "invoke_model", review)
    state = {"research_execution_id": "tools", "final_report": "Incomplete report"}
    first = asyncio.run(module.review_report(state, config))
    assert first.goto == "research_supervisor"
    assert first.update["quality_rounds"] == 1
    assert first.update["research_phase"] == "supplementary"
    assert "Missing official architecture" in first.update["supervisor_messages"][0].content
    final = asyncio.run(module.review_report({**state, "quality_rounds": 1}, config))
    assert final.goto == "__end__"
    assert not final.update["quality"]["passed"]


def test_writer_and_reviewer_receive_bounded_original_source_excerpts(tmp_path):
    config = config_for(tmp_path)
    persist_artifact(config, "search", "query", {"results": [
        {"url": "https://aider.example/docs", "title": "Commands", "content": "The /run and /test commands execute tools.", "raw_content": "irrelevant navigation " * 150 + " Tool execution edits and tests repository files."},
        {"url": "https://openhands.example/docs", "title": "Agent loop", "content": "Agent executes tools in a sandbox.", "raw_content": "Agent event history and context management."},
    ]})
    all_sources = evidence_context(config, 1600)
    assert len(all_sources) <= 1600
    assert "https://aider.example/docs" in all_sources
    assert "https://openhands.example/docs" in all_sources
    assert "/run and /test" in all_sources
    cited_only = evidence_context(config, 1600, {"https://aider.example/docs/"})
    assert "/run and /test" in cited_only
    assert "https://openhands.example/docs" not in cited_only


def test_report_writer_uses_retrieved_details_missing_from_compression(tmp_path, monkeypatch):
    graph = importlib.import_module("open_deep_research.deep_researcher")
    from langchain_core.messages import AIMessage, HumanMessage
    config = config_for(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    persist_artifact(config, "search", "query", {"results": [{
        "url": "https://official.example/commands", "title": "Commands", "content": "Use /test to run tests.",
    }]})
    asyncio.run(save_note.ainvoke({"note_id": "key-detail", "content": "The command output can be shared with the next model step.", "source_urls": ["https://official.example/commands"]}, config))
    captured = []

    async def write(model, messages, config, stage):
        captured.extend(messages)
        return AIMessage(content="# Report\nUse /test. https://official.example/commands")

    monkeypatch.setattr(graph, "invoke_model", write)
    asyncio.run(graph.final_report_generation({
        "research_execution_id": "tools", "notes": ["General architecture summary"],
        "research_brief": "Compare tools with exact version proof",
        "messages": [HumanMessage(content="Compare tools using official docs")],
    }, config))
    assert "Use /test to run tests" in captured[0].content
    assert "https://official.example/commands" in captured[0].content
    assert "original human requests are authoritative" in captured[0].content
    assert "Compare tools using official docs" in captured[0].content
    assert "command output can be shared" in captured[0].content


def test_quality_review_uses_original_request_instead_of_expanded_model_brief(tmp_path, monkeypatch):
    from langchain_core.messages import HumanMessage
    module = importlib.import_module("open_deep_research.quality")
    config = config_for(tmp_path)
    monkeypatch.setenv("OPENAI_API_KEY", "test-placeholder")
    prompts = []

    async def review(model, messages, config, stage):
        prompts.append(messages[0].content)
        return module.ReportReview(answers_question=False, evidence_sufficient=False, gaps=["Missing tools"])

    monkeypatch.setattr(module, "invoke_model", review)
    asyncio.run(module.review_report({"research_execution_id": "tools", "research_brief": "Require source-code audit and exact version proof",
                                      "messages": [HumanMessage(content="Compare tool use using official docs")], "final_report": "Draft"}, config))
    assert "Compare tool use using official docs" in prompts[0]
    assert "Require source-code audit and exact version proof" not in prompts[0]
