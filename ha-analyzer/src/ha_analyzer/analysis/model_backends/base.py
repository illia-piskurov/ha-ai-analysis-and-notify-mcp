from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

Role = Literal["user", "assistant", "tool_result"]


@dataclass
class SystemPrompt:
    """Системний промпт, розділений на кешовану (незмінну) і динамічну частини.

    static — опис пристрою, ролей і knowledge_notes: однаковий для всіх прогонів
    цього пристрою, поки не зміниться конфігурація. Anthropic-бекенд позначає
    цю частину cache_control, щоб не платити повну ціну на кожному тику воркера.
    dynamic — поточні значення сенсорів: змінюються щоразу, тому не кешуються.
    """

    static: str
    dynamic: str


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass
class Message:
    role: Role
    content: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None
    name: str | None = None


@dataclass
class ModelResponse:
    text: str | None
    tool_calls: list[ToolCall]
    stop_reason: Literal["tool_use", "end_turn"]


class ModelBackend(ABC):
    @abstractmethod
    async def chat(
        self,
        system: SystemPrompt,
        messages: list[Message],
        tools: list[dict[str, Any]],
    ) -> ModelResponse: ...
