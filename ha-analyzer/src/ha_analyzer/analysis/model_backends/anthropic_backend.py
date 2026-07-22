from typing import Any

from anthropic import AsyncAnthropic

from .base import Message, ModelBackend, ModelResponse, SystemPrompt, ToolCall


def _to_anthropic_messages(messages: list[Message]) -> list[dict[str, Any]]:
    result = []
    for m in messages:
        if m.role == "user":
            result.append({"role": "user", "content": m.content or ""})
        elif m.role == "assistant":
            blocks: list[dict[str, Any]] = []
            if m.content:
                blocks.append({"type": "text", "text": m.content})
            for tc in m.tool_calls:
                blocks.append({"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.arguments})
            result.append({"role": "assistant", "content": blocks})
        elif m.role == "tool_result":
            result.append(
                {
                    "role": "user",
                    "content": [
                        {"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.content or ""}
                    ],
                }
            )
    return result


class AnthropicBackend(ModelBackend):
    def __init__(self, api_key: str, model: str = "claude-sonnet-5", max_tokens: int = 4096):
        self.client = AsyncAnthropic(api_key=api_key)
        self.model = model
        self.max_tokens = max_tokens

    async def chat(self, system: SystemPrompt, messages: list[Message], tools: list[dict[str, Any]]) -> ModelResponse:
        anthropic_tools = [
            {"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools
        ]
        # Статична частина (ролі + knowledge_notes) не змінюється між тиками воркера,
        # тож кешуємо саме її — динамічні поточні значення йдуть окремим блоком без кешу.
        system_blocks = [
            {"type": "text", "text": system.static, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": system.dynamic},
        ]
        resp = await self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system_blocks,
            messages=_to_anthropic_messages(messages),
            tools=anthropic_tools,
        )
        text_parts = []
        tool_calls = []
        for block in resp.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                tool_calls.append(ToolCall(id=block.id, name=block.name, arguments=block.input))
        return ModelResponse(
            text="\n".join(text_parts) or None,
            tool_calls=tool_calls,
            stop_reason="tool_use" if tool_calls else "end_turn",
        )
