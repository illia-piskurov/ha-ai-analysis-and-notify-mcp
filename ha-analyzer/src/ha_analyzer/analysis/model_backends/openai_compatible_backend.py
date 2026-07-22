import json
from typing import Any

from openai import AsyncOpenAI

from .base import Message, ModelBackend, ModelResponse, SystemPrompt, ToolCall


def _to_openai_messages(messages: list[Message]) -> list[dict[str, Any]]:
    result = []
    for m in messages:
        if m.role == "user":
            result.append({"role": "user", "content": m.content or ""})
        elif m.role == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": m.content}
            if m.tool_calls:
                entry["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.name, "arguments": json.dumps(tc.arguments, ensure_ascii=False)},
                    }
                    for tc in m.tool_calls
                ]
            result.append(entry)
        elif m.role == "tool_result":
            result.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content or ""})
    return result


class OpenAICompatibleBackend(ModelBackend):
    """Works with any OpenAI-compatible /v1 endpoint: LM Studio, Ollama, OpenRouter, vLLM, etc."""

    def __init__(self, base_url: str, api_key: str, model: str, max_tokens: int = 4096):
        self.client = AsyncOpenAI(base_url=base_url, api_key=api_key)
        self.model = model
        self.max_tokens = max_tokens

    async def chat(self, system: SystemPrompt, messages: list[Message], tools: list[dict[str, Any]]) -> ModelResponse:
        # OpenAI-сумісний /v1/chat/completions не підтримує cache_control — просто
        # склеюємо статичну і динамічну частини в один system-текст.
        combined_system = f"{system.static}\n\n{system.dynamic}"
        openai_messages = [{"role": "system", "content": combined_system}] + _to_openai_messages(messages)
        openai_tools = [
            {
                "type": "function",
                "function": {"name": t["name"], "description": t["description"], "parameters": t["parameters"]},
            }
            for t in tools
        ]
        resp = await self.client.chat.completions.create(
            model=self.model,
            messages=openai_messages,
            tools=openai_tools or None,
            max_tokens=self.max_tokens,
        )
        msg = resp.choices[0].message
        tool_calls = []
        if msg.tool_calls:
            for tc in msg.tool_calls:
                tool_calls.append(
                    ToolCall(id=tc.id, name=tc.function.name, arguments=json.loads(tc.function.arguments))
                )
        return ModelResponse(
            text=msg.content,
            tool_calls=tool_calls,
            stop_reason="tool_use" if tool_calls else "end_turn",
        )
