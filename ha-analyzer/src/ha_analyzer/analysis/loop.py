from dataclasses import dataclass, field
from typing import Any

from ..db import get_session
from ..models import Device
from .model_backends.base import Message, ModelBackend, SystemPrompt, ToolCall
from .prompt_builder import build_system_prompt
from .tools import (
    GET_DEVICE_HISTORY_TOOL,
    NOTIFY_TOOL,
    SEARCH_INCIDENTS_TOOL,
    make_history_tool,
    make_notify_tool,
    make_search_incidents_tool,
)


def _get_device_type_key(device_id: int) -> str:
    session = get_session()
    try:
        return session.query(Device).filter_by(id=device_id).one().device_type.key
    finally:
        session.close()

INITIAL_PROMPT = (
    "Проаналізуй поточний стан пристрою за наданими показниками. Якщо для впевненого висновку "
    "потрібна історія якогось показника — запитай через get_device_history. Якщо виявиш реальну "
    "аномалію обладнання (не несправність сенсора) — виклич notify_anomaly. Після цього дай "
    "фінальний текстовий висновок."
)


@dataclass
class AnalysisResult:
    verdict: str
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    notifications: list[dict[str, Any]] = field(default_factory=list)


async def _run_agentic_loop(
    device_id: int,
    device_name: str,
    backend: ModelBackend,
    system: SystemPrompt,
    initial_prompt: str,
    max_turns: int,
    trigger_rule_id: int | None = None,
) -> AnalysisResult:
    tools = [GET_DEVICE_HISTORY_TOOL, NOTIFY_TOOL, SEARCH_INCIDENTS_TOOL]
    notifications: list[dict[str, Any]] = []
    dispatch = {
        "get_device_history": make_history_tool(device_id),
        "notify_anomaly": make_notify_tool(device_id, device_name, trigger_rule_id, notifications),
        "search_similar_incidents": make_search_incidents_tool(_get_device_type_key(device_id)),
    }
    tool_call_log: list[dict[str, Any]] = []

    messages: list[Message] = [Message(role="user", content=initial_prompt)]

    for _ in range(max_turns):
        response = await backend.chat(system=system, messages=messages, tools=tools)

        if not response.tool_calls:
            return AnalysisResult(
                verdict=response.text or "(модель не дала текстової відповіді)",
                tool_calls=tool_call_log,
                notifications=notifications,
            )

        messages.append(Message(role="assistant", content=response.text, tool_calls=response.tool_calls))
        for tc in response.tool_calls:
            result = await _run_tool(dispatch, tc)
            tool_call_log.append({"name": tc.name, "arguments": tc.arguments, "result": result})
            messages.append(Message(role="tool_result", content=result, tool_call_id=tc.id, name=tc.name))

    return AnalysisResult(
        verdict="Не вдалося отримати остаточний висновок за відведену кількість кроків.",
        tool_calls=tool_call_log,
        notifications=notifications,
    )


async def analyze_device(
    device_id: int, device_name: str, backend: ModelBackend, max_turns: int = 12
) -> AnalysisResult:
    """Повний періодичний огляд (страховий прохід, без прив'язки до конкретного правила)."""
    system = await build_system_prompt(device_id)
    return await _run_agentic_loop(device_id, device_name, backend, system, INITIAL_PROMPT, max_turns)


async def analyze_triggered_device(
    device_id: int,
    device_name: str,
    backend: ModelBackend,
    rule_message_hint: str,
    role_key: str,
    current_value: str | None,
    trigger_rule_id: int | None = None,
    max_turns: int = 12,
) -> AnalysisResult:
    """Аналіз, викликаний rule_engine після спрацювання конкретного TriggerRule.

    Та сама модель даних/тули, що й analyze_device (переюзаємо build_system_prompt —
    кешована static-частина не змінюється), але initial-промпт вказує моделі саме на те,
    що спрацювало, щоб вона перевірила known_fault і за потреби викликала notify_anomaly.
    """
    system = await build_system_prompt(device_id)
    initial_prompt = (
        f"Спрацювало правило моніторингу: {rule_message_hint}\n"
        f"Показник {role_key} = {current_value}.\n"
        "Перевір, чи це реальна аномалія обладнання, чи відома несправність сенсора "
        "(див. 'Відомі несправності сенсорів' у знаннях нижче). За потреби подивись історію "
        "через get_device_history. За потреби виклич search_similar_incidents, щоб перевірити, чи це вже "
        "відома проблема з занотованим вирішенням. Якщо це реальна аномалія — виклич notify_anomaly з "
        "якісним поясненням українською (врахуй знайдене минуле вирішення, якщо є). Якщо це хибне "
        "спрацювання (known_fault) — коротко поясни чому і НЕ викликай notify_anomaly."
    )
    return await _run_agentic_loop(
        device_id, device_name, backend, system, initial_prompt, max_turns, trigger_rule_id=trigger_rule_id
    )


async def _run_tool(dispatch: dict, tc: ToolCall) -> str:
    fn = dispatch.get(tc.name)
    if fn is None:
        return f"Невідомий інструмент: {tc.name}"
    try:
        return await fn(**tc.arguments)
    except Exception as exc:  # noqa: BLE001 - surfaced back to the model, not raised
        return f"Помилка виклику інструмента: {exc}"
