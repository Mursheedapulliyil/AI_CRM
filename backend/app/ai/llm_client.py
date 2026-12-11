"""The ONE place that knows which language model is behind the assistant.

The rest of the agent talks to any model through the same tiny interface: give it the conversation and the list of
tools, get back either plain text or a request to call tools. Each provider is one class here that translates this
shape to that provider's API, and LLM_PROVIDER in .env selects it ("mock" or "anthropic").

Conversation format used everywhere (neutral, not tied to any provider):
    {"role": "user",      "content": "text"}
    {"role": "assistant", "content": "text or None", "tool_calls": [{"id": ..., "name": ..., "arguments": {...}}]}
    {"role": "tool",      "tool_call_id": ..., "name": ..., "content": "<JSON text of the tool result>"}
"""
import base64
import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.config import settings
from app.core.exceptions import AIUnavailableError

log = logging.getLogger(__name__)

DEFAULT_ANTHROPIC_MODEL = "claude-haiku-5-5"  # cheap and fast for development; set LLM_MODEL for the final demo
DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
REFUSAL_TEXT = "Sorry, I can't help with that request here. Please contact our support team."


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    signature: str | None = None  # Gemini only: a token it hands out with a tool call and requires back on the next request


@dataclass
class LLMReply:
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLMClient(Protocol):
    def generate(self, system: str, messages: list[dict], tools: list[dict]) -> LLMReply:
        """Return the model's next step: tool calls to run, or the final text for the customer."""
        ...


def to_anthropic_messages(messages: list[dict]) -> list[dict]:
    """Neutral history -> Anthropic messages.

    - An assistant turn becomes text + tool_use blocks.
    - The results of the tools it called go back together in ONE user message (as tool_result blocks).
    - A tool call with no stored result (e.g. the server stopped mid-way) is dropped, because Anthropic rejects a
      tool_use that is not followed by its result.
    """
    results = {m["tool_call_id"]: m["content"] for m in messages if m["role"] == "tool"}
    out: list[dict] = []
    pending_results: list[dict] = []

    def flush() -> None:
        if pending_results:
            out.append({"role": "user", "content": list(pending_results)})
            pending_results.clear()

    for m in messages:
        role = m["role"]
        if role == "tool":
            continue  # emitted right after the assistant turn that asked for it
        flush()
        if role == "user":
            out.append({"role": "user", "content": m["content"]})
            continue
        blocks: list[dict[str, Any]] = []
        if m.get("content"):
            blocks.append({"type": "text", "text": m["content"]})
        answered = [c for c in (m.get("tool_calls") or []) if c["id"] in results]
        for c in answered:
            blocks.append({"type": "tool_use", "id": c["id"], "name": c["name"], "input": c.get("arguments") or {}})
        if not blocks:
            continue
        out.append({"role": "assistant", "content": blocks})
        for c in answered:
            pending_results.append({"type": "tool_result", "tool_use_id": c["id"], "content": results[c["id"]]})
    flush()
    return out


def to_anthropic_tools(tools: list[dict]) -> list[dict]:
    return [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]


class AnthropicLLM:
    """Claude through the official SDK. The key comes from LLM_API_KEY and is never logged or returned."""

    def __init__(self, api_key: str, model: str, client: Any = None):
        self.model = model
        if client is not None:  # tests inject a fake here, so no network is used
            self.client = client
        else:
            import anthropic

            self.client = anthropic.Anthropic(api_key=api_key, timeout=settings.llm_timeout_seconds, max_retries=2)

    def generate(self, system: str, messages: list[dict], tools: list[dict]) -> LLMReply:
        response = self.client.messages.create(
            model=self.model,
            max_tokens=settings.llm_max_output_tokens,
            system=system,
            messages=to_anthropic_messages(messages),
            tools=to_anthropic_tools(tools),
            cache_control={"type": "ephemeral"},  # the system prompt and tool list are identical on every call
        )
        if getattr(response, "stop_reason", None) == "refusal":
            return LLMReply(text=REFUSAL_TEXT)
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                calls.append(ToolCall(id=block.id, name=block.name, arguments=dict(block.input or {})))
            # "thinking" blocks are the model's private reasoning: not shown and not stored
        return LLMReply(text="\n".join(p for p in text_parts if p).strip() or None, tool_calls=calls)


def _json_or_text(text: str) -> dict:
    """A tool result is stored as JSON text; Gemini wants an object."""
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        return {"result": text}
    return value if isinstance(value, dict) else {"result": value}


def to_gemini_contents(messages: list[dict], types: Any) -> list[Any]:
    """Neutral history -> Gemini contents (roles are "user" and "model"; tool results travel as a "user" turn of
    function_response parts). Same rule as for Claude: a tool call with no stored result is dropped."""
    results = {m["tool_call_id"]: m["content"] for m in messages if m["role"] == "tool"}
    out: list[Any] = []
    pending: list[Any] = []

    def flush() -> None:
        if pending:
            out.append(types.Content(role="user", parts=list(pending)))
            pending.clear()

    for m in messages:
        role = m["role"]
        if role == "tool":
            continue
        flush()
        if role == "user":
            out.append(types.Content(role="user", parts=[types.Part(text=m["content"])]))
            continue
        parts: list[Any] = []
        if m.get("content"):
            parts.append(types.Part(text=m["content"]))
        answered = [c for c in (m.get("tool_calls") or []) if c["id"] in results]
        for c in answered:
            signature = base64.b64decode(c["signature"]) if c.get("signature") else None
            parts.append(types.Part(
                function_call=types.FunctionCall(name=c["name"], args=c.get("arguments") or {}), thought_signature=signature,
            ))
        if not parts:
            continue
        out.append(types.Content(role="model", parts=parts))
        for c in answered:
            pending.append(types.Part.from_function_response(name=c["name"], response=_json_or_text(results[c["id"]])))
    flush()
    return out


class GeminiLLM:
    """Google Gemini through the official google-genai SDK. The key comes from LLM_API_KEY and is never logged."""

    def __init__(self, api_key: str, model: str, client: Any = None, types_module: Any = None):
        self.model = model
        if client is not None:  # tests inject fakes here, so no network is used
            self.client, self.types = client, types_module
            return
        from google import genai
        from google.genai import types

        self.types = types
        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=int(settings.llm_timeout_seconds * 1000)))

    def generate(self, system: str, messages: list[dict], tools: list[dict]) -> LLMReply:
        t = self.types
        declarations = [
            t.FunctionDeclaration(name=x["name"], description=x["description"], parameters_json_schema=x["parameters"]) for x in tools
        ]
        config = t.GenerateContentConfig(
            system_instruction=system,
            tools=[t.Tool(function_declarations=declarations)] if declarations else None,
            max_output_tokens=settings.llm_max_output_tokens,
            # OUR agent runs the tools (with the safety rules); the SDK must not run them by itself.
            automatic_function_calling=t.AutomaticFunctionCallingConfig(disable=True),
        )
        response = self.client.models.generate_content(model=self.model, contents=to_gemini_contents(messages, t), config=config)

        candidates = getattr(response, "candidates", None) or []
        if not candidates:  # the prompt itself was blocked
            return LLMReply(text=REFUSAL_TEXT)
        candidate = candidates[0]
        parts = getattr(getattr(candidate, "content", None), "parts", None) or []
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for part in parts:
            if getattr(part, "thought", False):
                continue  # private reasoning summary: not shown and not stored
            if getattr(part, "function_call", None):
                fc = part.function_call
                sig = getattr(part, "thought_signature", None)
                calls.append(ToolCall(
                    id=getattr(fc, "id", None) or f"call_{uuid.uuid4().hex[:24]}", name=fc.name, arguments=dict(fc.args or {}),
                    signature=base64.b64encode(sig).decode() if sig else None,
                ))
            elif getattr(part, "text", None):
                text_parts.append(part.text)
        text = "\n".join(text_parts).strip() or None
        if not calls and not text and "SAFETY" in str(getattr(candidate, "finish_reason", "")).upper():
            return LLMReply(text=REFUSAL_TEXT)
        return LLMReply(text=text, tool_calls=calls)


def get_llm_client() -> LLMClient:
    provider = settings.llm_provider.lower()
    if provider == "mock":
        from app.ai.mock_llm import MockLLM

        return MockLLM()
    if provider == "gemini":
        if not settings.llm_api_key.strip():
            log.error("LLM_PROVIDER=gemini but LLM_API_KEY is empty")
            raise AIUnavailableError("The assistant is not configured yet. Please contact support.")
        return GeminiLLM(settings.llm_api_key.strip(), settings.llm_model.strip() or DEFAULT_GEMINI_MODEL)
    if provider == "anthropic":
        if not settings.llm_api_key.strip():
            log.error("LLM_PROVIDER=anthropic but LLM_API_KEY is empty")
            raise AIUnavailableError("The assistant is not configured yet. Please contact support.")
        return AnthropicLLM(settings.llm_api_key.strip(), settings.llm_model.strip() or DEFAULT_ANTHROPIC_MODEL)
    raise AIUnavailableError(f"The AI provider '{settings.llm_provider}' is not available. Use LLM_PROVIDER=mock, gemini or anthropic.")
