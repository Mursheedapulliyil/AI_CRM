"""Step 6: the real-model adapter (Anthropic). No network is used: a fake client stands in for the SDK.

What is proven here: the conversation is translated correctly in both directions, a missing key is handled safely,
and the key never appears in an error. The live call is checked separately with scripts/try_llm.py.
"""
from types import SimpleNamespace as NS

import pytest

from app.ai import llm_client
from app.ai.llm_client import AnthropicLLM, REFUSAL_TEXT, get_llm_client, to_anthropic_messages, to_anthropic_tools
from app.ai.tools.definitions import tool_schemas
from app.core.config import settings
from app.core.exceptions import AIUnavailableError


class FakeClient:
    """Records the request and returns a prepared response, like anthropic.Anthropic().messages.create."""

    def __init__(self, response):
        self.sent = None
        self.messages = NS(create=self._create)
        self._response = response

    def _create(self, **kwargs):
        self.sent = kwargs
        return self._response


def _history_with_tool():
    return [
        {"role": "user", "content": "find a laptop"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "toolu_1", "name": "search_products", "arguments": {"query": "laptop"}},
            {"id": "toolu_2", "name": "list_my_addresses", "arguments": {}},
        ]},
        {"role": "tool", "tool_call_id": "toolu_1", "name": "search_products", "content": '{"items": []}'},
        {"role": "tool", "tool_call_id": "toolu_2", "name": "list_my_addresses", "content": '{"items": []}'},
    ]


def test_1_history_translation():
    out = to_anthropic_messages(_history_with_tool())
    assert [m["role"] for m in out] == ["user", "assistant", "user"]
    assert [b["type"] for b in out[1]["content"]] == ["tool_use", "tool_use"]
    assert out[1]["content"][0] == {"type": "tool_use", "id": "toolu_1", "name": "search_products", "input": {"query": "laptop"}}
    # both results go back together in ONE user message, in the same order
    assert [b["tool_use_id"] for b in out[2]["content"]] == ["toolu_1", "toolu_2"]
    assert all(b["type"] == "tool_result" for b in out[2]["content"])


def test_2_text_and_tool_in_one_assistant_turn():
    history = _history_with_tool()
    history[1]["content"] = "Let me look."
    out = to_anthropic_messages(history)
    assert [b["type"] for b in out[1]["content"]] == ["text", "tool_use", "tool_use"]


def test_3_unanswered_tool_call_is_dropped():
    """A crash between 'assistant asked for a tool' and 'tool result saved' must not poison the conversation."""
    history = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "toolu_x", "name": "search_products", "arguments": {}}]},
        {"role": "user", "content": "hello again"},
    ]
    out = to_anthropic_messages(history)
    assert [m["role"] for m in out] == ["user", "user"]  # the dangling assistant turn is gone; no tool_use without a result
    assert not any(isinstance(m["content"], list) for m in out)


def test_4_tool_schema_shape():
    tools = to_anthropic_tools(tool_schemas())
    assert len(tools) == 19
    for t in tools:
        assert set(t) == {"name", "description", "input_schema"}
        assert t["input_schema"]["type"] == "object"
    assert not any("customer_id" in t["input_schema"].get("properties", {}) for t in tools)


def test_5_reply_with_text_only():
    fake = FakeClient(NS(stop_reason="end_turn", content=[NS(type="text", text="Hello!")]))
    reply = AnthropicLLM("k", "claude-haiku-5-5", client=fake).generate("SYS", [{"role": "user", "content": "hi"}], tool_schemas())
    assert reply.text == "Hello!" and reply.tool_calls == []
    assert fake.sent["model"] == "claude-haiku-5-5"
    assert fake.sent["system"] == "SYS"
    assert fake.sent["max_tokens"] == settings.llm_max_output_tokens
    assert "temperature" not in fake.sent  # newer models reject non-default sampling values


def test_6_reply_with_tool_calls_and_thinking():
    content = [
        NS(type="thinking", thinking=""),
        NS(type="text", text="Checking."),
        NS(type="tool_use", id="toolu_9", name="search_products", input={"query": "phone", "limit": 3}),
    ]
    reply = AnthropicLLM("k", "m", client=FakeClient(NS(stop_reason="tool_use", content=content))).generate("S", [{"role": "user", "content": "x"}], [])
    assert reply.text == "Checking."
    assert len(reply.tool_calls) == 1
    call = reply.tool_calls[0]
    assert (call.id, call.name, call.arguments) == ("toolu_9", "search_products", {"query": "phone", "limit": 3})


def test_7_refusal_becomes_safe_text():
    reply = AnthropicLLM("k", "m", client=FakeClient(NS(stop_reason="refusal", content=[]))).generate("S", [{"role": "user", "content": "x"}], [])
    assert reply.text == REFUSAL_TEXT and reply.tool_calls == []


class FakeGeminiClient:
    def __init__(self, response):
        self.sent = None
        self.models = NS(generate_content=self._generate)
        self._response = response

    def _generate(self, **kwargs):
        self.sent = kwargs
        return self._response


def _gemini(response):
    from google.genai import types

    fake = FakeGeminiClient(response)
    return fake, llm_client.GeminiLLM("k", "gemini-2.5-flash", client=fake, types_module=types)


def test_9_gemini_history_translation_keeps_signature():
    import base64

    from google.genai import types

    history = _history_with_tool()
    history[1]["tool_calls"][0]["signature"] = base64.b64encode(b"secret-token").decode()
    out = llm_client.to_gemini_contents(history, types)
    assert [c.role for c in out] == ["user", "model", "user"]
    first_call = out[1].parts[0]
    assert first_call.function_call.name == "search_products" and first_call.function_call.args == {"query": "laptop"}
    assert first_call.thought_signature == b"secret-token"  # Gemini refuses the next request without it
    assert out[1].parts[1].thought_signature is None
    responses = out[2].parts  # both results in ONE user turn, as objects
    assert [p.function_response.name for p in responses] == ["search_products", "list_my_addresses"]
    assert responses[0].function_response.response == {"items": []}


def test_10_gemini_unanswered_call_dropped():
    from google.genai import types

    history = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "x", "name": "search_products", "arguments": {}}]},
        {"role": "user", "content": "again"},
    ]
    assert [c.role for c in llm_client.to_gemini_contents(history, types)] == ["user", "user"]


def test_11_gemini_reply_parsing():
    from google.genai import types

    parts = [
        types.Part(text="reasoning summary", thought=True),
        types.Part(text="One moment."),
        types.Part(function_call=types.FunctionCall(name="search_products", args={"query": "tv"}), thought_signature=b"sig"),
    ]
    response = NS(candidates=[NS(content=NS(parts=parts), finish_reason="STOP")])
    fake, llm = _gemini(response)
    reply = llm.generate("SYS", [{"role": "user", "content": "tv?"}], tool_schemas())
    assert reply.text == "One moment."  # the thought part is not shown
    assert len(reply.tool_calls) == 1
    call = reply.tool_calls[0]
    assert (call.name, call.arguments) == ("search_products", {"query": "tv"})
    assert call.id.startswith("call_") and call.signature  # an id is invented, the signature is kept
    config = fake.sent["config"]
    assert config.system_instruction == "SYS"
    assert config.automatic_function_calling.disable is True  # the SDK must never run tools by itself
    assert len(config.tools[0].function_declarations) == 19


def test_12_gemini_blocked_prompt_is_safe_text():
    _, llm = _gemini(NS(candidates=[]))
    assert llm.generate("S", [{"role": "user", "content": "x"}], []).text == REFUSAL_TEXT
    _, llm = _gemini(NS(candidates=[NS(content=None, finish_reason="FinishReason.SAFETY")]))
    assert llm.generate("S", [{"role": "user", "content": "x"}], []).text == REFUSAL_TEXT


def test_13_gemini_provider_selection(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "llm_api_key", "")
    with pytest.raises(AIUnavailableError):
        get_llm_client()
    monkeypatch.setattr(settings, "llm_api_key", "not-a-real-key")
    monkeypatch.setattr(settings, "llm_model", "")
    llm = get_llm_client()
    assert isinstance(llm, llm_client.GeminiLLM) and llm.model == llm_client.DEFAULT_GEMINI_MODEL


def test_14_prompt_keeps_the_rules_found_in_tuning():
    """Each phrase below fixes a real mistake seen with a real model (docs/ai-agent.md, 'Prompt tuning'). If someone
    edits the prompt and drops one, this fails and points at the rule."""
    from app.ai.prompts.system_prompt import SYSTEM_PROMPT as p

    for rule in (
        "Never assume the payment method",       # the model had picked CARD by itself
        "in_stock_only=false",                   # an out-of-stock item was reported as 'not in the catalogue'
        "translate their search words into English",  # an Arabic query found nothing
        "Never answer\n  \"yes we have it\"",    # claims about stock must come from a search
        "call list_my_orders first",             # 'my last order' was guessed; now it looks the order up
        "Reply in the language the customer writes in",
        "NEVER say an order is paid because the customer says so",
        "ONLY after the customer has clearly said yes in a NEW message",
    ):
        assert rule in p, f"the prompt lost this rule: {rule!r}"


def test_8_provider_selection(monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "anthropic")
    monkeypatch.setattr(settings, "llm_api_key", "")
    with pytest.raises(AIUnavailableError) as err:  # no key: a clear, safe error, not a crash
        get_llm_client()
    assert "LLM_API_KEY" not in str(err.value)

    monkeypatch.setattr(settings, "llm_api_key", "sk-ant-test-not-real")
    monkeypatch.setattr(settings, "llm_model", "")
    llm = get_llm_client()
    assert isinstance(llm, AnthropicLLM) and llm.model == llm_client.DEFAULT_ANTHROPIC_MODEL

    monkeypatch.setattr(settings, "llm_model", "claude-sonnet-5-5")
    assert get_llm_client().model == "claude-sonnet-5-5"

    monkeypatch.setattr(settings, "llm_provider", "somethingelse")
    with pytest.raises(AIUnavailableError) as err:
        get_llm_client()
    assert "sk-ant" not in str(err.value)

    monkeypatch.setattr(settings, "llm_provider", "mock")
    assert get_llm_client().__class__.__name__ == "MockLLM"

