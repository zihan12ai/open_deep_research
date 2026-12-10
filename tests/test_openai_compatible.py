"""Exercise the research graph against a local OpenAI-compatible HTTP endpoint."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from open_deep_research import utils
from open_deep_research.deep_researcher import deep_researcher


@pytest.fixture
def relay():
    class Requests(list):
        failure_model = None
        failure_status = 524
        failures_remaining = 0
        review_failures = 0

    requests = Requests()
    structured_results = {
        "ClarifyWithUser": {
            "need_clarification": False,
            "question": "",
            "verification": "Starting research.",
        },
        "ResearchQuestion": {"research_brief": "Compare coding agent architectures."},
        "Summary": {"summary": "Agents use tools.", "key_excerpts": "Tool calling."},
        "ReportReview": {"answers_question": True, "evidence_sufficient": True, "gaps": []},
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), body))
            pending = set()
            for message in body.get("messages", []):
                if (pending and message["role"] != "tool") or (message["role"] == "tool" and message.get("tool_call_id") not in pending):
                    self.send_error(400, "Tool calls require matching responses before the next message")
                    return
                if message["role"] == "tool":
                    pending.remove(message["tool_call_id"])
                pending.update(call["id"] for call in message.get("tool_calls", []))
            if pending:
                self.send_error(400, "Unanswered tool calls")
                return
            if body["model"] == requests.failure_model and requests.failures_remaining:
                requests.failures_remaining -= 1
                data = json.dumps({"error": {"message": "Injected upstream failure", "type": "server_error"}}).encode()
                self.send_response(requests.failure_status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
            tools = {tool["function"]["name"] for tool in body.get("tools", [])}
            native_schema = body.get("response_format", {}).get("json_schema", {}).get("name")
            message = {"role": "assistant", "content": "Research findings with source https://example.org/docs"}
            call_name = None
            args = None
            values = dict(structured_results)
            if (native_schema == "ReportReview" or "ReportReview" in tools) and requests.review_failures:
                requests.review_failures -= 1
                values["ReportReview"] = {"answers_question": False, "evidence_sufficient": False, "gaps": ["Investigate missing evidence"]}
            if native_schema:
                message["content"] = json.dumps(values[native_schema])
            elif tools & structured_results.keys():
                call_name = next(iter(tools & structured_results.keys()))
                args = values[call_name]
            elif "ConductResearch" in tools:
                completed = any(
                    call["function"]["name"] == "ConductResearch"
                    for m in body["messages"] for call in m.get("tool_calls", [])
                )
                call_name = "ResearchComplete" if completed else "ConductResearch"
                args = {} if completed else {"research_topic": "Research coding agent tool use."}
            elif "tavily_search" in tools:
                searched = any(
                    call["function"]["name"] == "tavily_search"
                    for m in body["messages"] for call in m.get("tool_calls", [])
                )
                if not searched:
                    call_name = "tavily_search"
                    args = {"queries": ["coding agent architecture"]}
            elif body["model"] == "relay-report":
                message["content"] = "# Coding agents\n\nThey use tools. [1](https://example.org/docs)"
            if call_name:
                message["content"] = None
                message["tool_calls"] = [{
                    "id": f"call_{len(requests)}",
                    "type": "function",
                    "function": {"name": call_name, "arguments": json.dumps(args)},
                }]
            response = {
                "id": f"chatcmpl-{len(requests)}",
                "object": "chat.completion",
                "created": 1,
                "model": body["model"],
                "choices": [{
                    "index": 0,
                    "message": message,
                    "finish_reason": "tool_calls" if call_name else "stop",
                }],
                "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
            }
            if body.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for delta, reason in [(message, None), ({}, "stop")]:
                    event = {"id": response["id"], "object": "chat.completion.chunk", "created": 1,
                             "model": body["model"], "choices": [{"index": 0, "delta": delta, "finish_reason": reason}]}
                    self.wfile.write(("data: " + json.dumps(event) + "\n\n").encode())
                    self.wfile.flush()
                self.wfile.write(b"data: [DONE]\n\n")
                self.wfile.flush()
                return
            data = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/v1", requests
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.mark.parametrize("method", ["function_calling", "json_schema"])
@pytest.mark.parametrize("review_failures", [0, 1])
def test_all_research_stages_use_relay(relay, monkeypatch, tmp_path, method, review_failures):
    base_url, requests = relay
    requests.review_failures = review_failures
    monkeypatch.setenv("OPENAI_API_KEY", "local-test-key")
    monkeypatch.setenv("GET_API_KEYS_FROM_CONFIG", "false")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")
    for name in ("OPENAI_BASE_URL", "OPENAI_STRUCTURED_OUTPUT_METHOD", "ALLOW_CLARIFICATION",
                 "SUMMARIZATION_MODEL", "RESEARCH_MODEL", "COMPRESSION_MODEL", "FINAL_REPORT_MODEL"):
        monkeypatch.delenv(name, raising=False)

    async def fake_search(queries, **kwargs):
        return [{
            "query": queries[0],
            "results": [{
                "url": "https://example.org/docs",
                "title": "Agent documentation",
                "content": "Agents use tools.",
                "raw_content": "Agents use tools to investigate and complete tasks.",
            }],
        }]

    monkeypatch.setattr(utils, "tavily_search_async", fake_search)
    config = {"configurable": {
        "openai_base_url": base_url,
        "openai_structured_output_method": method,
        "summarization_model": "openai:relay-summary",
        "research_model": "openai:relay-research",
        "compression_model": "openai:relay-compress",
        "final_report_model": "openai:relay-report",
        "allow_clarification": True,
        "search_api": "tavily",
        "max_structured_output_retries": 1,
        "artifacts_dir": str(tmp_path),
        "max_quality_revisions": review_failures,
    }}
    result = asyncio.run(deep_researcher.ainvoke(
        {"messages": [{"role": "user", "content": "Compare coding agents."}]}, config,
    ))

    assert result["final_report"].startswith("# Coding agents")
    assert "https://example.org/docs" in result["final_report"]
    assert {body["model"] for _, _, body in requests} == {
        "relay-summary", "relay-research", "relay-compress", "relay-report",
    }
    assert len(requests) == 10 + 3 * review_failures
    assert all(path == "/v1/chat/completions" for path, _, _ in requests)
    assert all(auth == "Bearer local-test-key" for _, auth, _ in requests)
    assert any(body.get("tools") for _, _, body in requests)
    assert any(body.get("response_format") for _, _, body in requests) == (method == "json_schema")


def test_environment_endpoint_and_provider_isolation(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "relay-test-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "anthropic-test-key")
    monkeypatch.setenv("GET_API_KEYS_FROM_CONFIG", "false")
    monkeypatch.setenv("OPENAI_BASE_URL", " https://relay.example/v1/ ")
    monkeypatch.setenv("OPENAI_STRUCTURED_OUTPUT_METHOD", "function_calling")
    assert utils.get_model_connection_config("openai:custom-alias", {}) == {
        "api_key": "relay-test-key", "base_url": "https://relay.example/v1", "timeout": 60, "max_retries": 0,
    }
    assert utils.get_model_connection_config("anthropic:claude-sonnet-4-20250514", {}) == {
        "api_key": "anthropic-test-key", "timeout": 60, "max_retries": 0,
    }
    assert utils.get_structured_output_kwargs("anthropic:claude-sonnet-4-20250514", {}) == {}
    monkeypatch.delenv("OPENAI_BASE_URL")
    assert "base_url" not in utils.get_model_connection_config("openai:gpt-4.1", {})


@pytest.mark.parametrize("status,failures,model_id,expect_success,attempts", [
    (524, 1, "relay-compress", True, 2),
    (524, 10, "relay-compress", False, 2),
    (401, 10, "relay-compress", False, 1),
    (524, 10, "relay-report", False, 2),
])
def test_http_failures_do_not_become_successful_reports(
    relay, monkeypatch, tmp_path, status, failures, model_id, expect_success, attempts,
):
    from open_deep_research.execution import ResearchExecutionError

    base_url, requests = relay
    requests.failure_model = model_id
    requests.failure_status = status
    requests.failures_remaining = failures
    monkeypatch.setenv("OPENAI_API_KEY", "local-test-key")
    monkeypatch.setenv("GET_API_KEYS_FROM_CONFIG", "false")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("LANGSMITH_TRACING", "false")

    async def search(queries, **kwargs):
        return [{"query": queries[0], "results": [{
            "title": "Documentation", "url": "https://example.org/docs", "content": "Evidence",
        }]}]

    monkeypatch.setattr(utils, "tavily_search_async", search)
    config = {"configurable": {
        "openai_base_url": base_url,
        "openai_structured_output_method": "function_calling",
        "summarization_model": "openai:relay-summary",
        "research_model": "openai:relay-research",
        "compression_model": "openai:relay-compress",
        "final_report_model": "openai:relay-report",
        "allow_clarification": False,
        "search_api": "tavily",
        "max_structured_output_retries": 2,
        "artifacts_dir": str(tmp_path),
        "max_quality_revisions": 0,
    }}

    async def run():
        return await deep_researcher.ainvoke({"messages": [{"role": "user", "content": "Compare coding agents."}]}, config)

    if expect_success:
        assert asyncio.run(run())["final_report"].startswith("# Coding agents")
    else:
        with pytest.raises(ResearchExecutionError, match=f"HTTP {status}"):
            asyncio.run(run())
        assert not list(tmp_path.glob("*/report-*.json"))
        if model_id == "relay-compress":
            assert not any(body["model"] == "relay-report" for _, _, body in requests)
    assert sum(body["model"] == model_id for _, _, body in requests) == attempts
    assert list(tmp_path.glob("*/notes-*.json"))
    assert list(tmp_path.glob("*/tool-*.json"))
    assert list(tmp_path.glob("*/failure-*.json"))
