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
    requests = []
    structured_results = {
        "ClarifyWithUser": {
            "need_clarification": False,
            "question": "",
            "verification": "Starting research.",
        },
        "ResearchQuestion": {"research_brief": "Compare coding agent architectures."},
        "Summary": {"summary": "Agents use tools.", "key_excerpts": "Tool calling."},
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), body))
            tools = {tool["function"]["name"] for tool in body.get("tools", [])}
            native_schema = body.get("response_format", {}).get("json_schema", {}).get("name")
            message = {"role": "assistant", "content": "Research findings with source https://example.org/docs"}
            call_name = None
            args = None
            if native_schema:
                message["content"] = json.dumps(structured_results[native_schema])
            elif tools & structured_results.keys():
                call_name = next(iter(tools & structured_results.keys()))
                args = structured_results[call_name]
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
def test_all_research_stages_use_relay(relay, monkeypatch, method):
    base_url, requests = relay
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
    }}
    result = asyncio.run(deep_researcher.ainvoke(
        {"messages": [{"role": "user", "content": "Compare coding agents."}]}, config,
    ))

    assert result["final_report"].startswith("# Coding agents")
    assert "https://example.org/docs" in result["final_report"]
    assert {body["model"] for _, _, body in requests} == {
        "relay-summary", "relay-research", "relay-compress", "relay-report",
    }
    assert len(requests) == 9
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
        "api_key": "relay-test-key", "base_url": "https://relay.example/v1",
    }
    assert utils.get_model_connection_config("anthropic:claude-sonnet-4-20250514", {}) == {
        "api_key": "anthropic-test-key",
    }
    assert utils.get_structured_output_kwargs("anthropic:claude-sonnet-4-20250514", {}) == {}
    monkeypatch.delenv("OPENAI_BASE_URL")
    assert "base_url" not in utils.get_model_connection_config("openai:gpt-4.1", {})
