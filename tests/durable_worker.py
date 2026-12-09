"""Subprocess fault fixture exercising the production graph and SQLite runner."""

import asyncio
import importlib
import json
import sys
from pathlib import Path

from langchain_core.messages import AIMessage

from open_deep_research.runtime import TaskStore, run_task
from open_deep_research.state import ResearchQuestion, Summary
from open_deep_research.quality import ReportReview

root = Path(sys.argv[1])
store = TaskStore(root)
task_id = sys.argv[2]
mode = sys.argv[3]
graph = importlib.import_module("open_deep_research.deep_researcher")
utils = importlib.import_module("open_deep_research.utils")
quality = importlib.import_module("open_deep_research.quality")
reviews = 0


async def invoke(model, messages, config, stage, **limits):
    global reviews
    if stage == "write_research_brief":
        with (root / "brief-count").open("a") as f:
            f.write("1\n")
        return ResearchQuestion(research_brief="Compare Aider and OpenHands in planning, tools and context.")
    if stage == "supervisor":
        completed = any(getattr(m, "name", None) == "ConductResearch" for m in messages)
        supplementary = any("focused supplementary investigation" in str(m.content) for m in messages)
        if supplementary:
            completed = any(getattr(m, "tool_call_id", None) == "research-two" for m in messages)
        return AIMessage(content="", tool_calls=[{
            "name": "ResearchComplete" if completed else "ConductResearch",
            "args": {} if completed else {"research_topic": "Compare Aider and OpenHands using official docs."},
            "id": "supervisor-complete" if completed else "research-two" if supplementary else "research-one",
        }])
    if stage == "researcher":
        searched = any(getattr(m, "name", None) == "tavily_search" for m in messages)
        return AIMessage(content="Findings" if searched else "", tool_calls=[] if searched else [{
            "name": "tavily_search", "args": {"queries": ["Aider OpenHands official docs"]}, "id": "search-one",
        }])
    if stage == "summarize_webpage":
        return Summary(summary="Agents plan and use tools, retaining context.", key_excerpts="Official docs.")
    if stage == "compress_research":
        (root / "at-compression").write_text("ready")
        if mode == "kill":
            await asyncio.sleep(120)
        if mode == "fail":
            raise RuntimeError("Injected compression failure")
        return AIMessage(content="Findings https://aider.chat/docs/ https://docs.openhands.dev/ https://github.com/OpenHands/OpenHands")
    if stage == "final_report_generation":
        return AIMessage(content="# Comparison\n\n|Dimension|Aider|OpenHands|\n|---|---|---|\n|Planning|User guided|Agent loop|\n|Tools|Edits|Sandbox|\n|Context|Repo map|History|\n\nSources: https://aider.chat/docs/ https://docs.openhands.dev/ https://github.com/OpenHands/OpenHands")
    if stage == "review_report":
        reviews += 1
        enough = mode != "partial" and not (mode == "revision" and reviews == 1)
        return ReportReview(answers_question=enough, evidence_sufficient=enough, gaps=[] if enough else ["Missing evidence"])
    raise AssertionError(stage)


class SearchClient:
    def __init__(self, **kwargs):
        pass

    async def search(self, query, **kwargs):
        with (root / "search-count").open("a") as f:
            f.write(query + "\n")
        return {"query": query, "results": [
            {"title": "Aider", "url": "https://aider.chat/docs/", "content": "Repo map", "raw_content": "Repo map official docs."},
            {"title": "OpenHands", "url": "https://docs.openhands.dev/", "content": "Agent loop"},
            {"title": "Code", "url": "https://github.com/OpenHands/OpenHands", "content": "Source code"},
        ]}


graph.invoke_model = invoke
utils.invoke_model = invoke
quality.invoke_model = invoke
utils.AsyncTavilyClient = SearchClient
result = asyncio.run(run_task(store, task_id))
print(json.dumps({"status": result["status"], "error": result["error"]}))
