from ..db import get_session
from ..models import KnowledgeNote
from .model_backends.base import SystemPrompt
from .snapshot import get_device_snapshot

KIND_LABELS = {
    "known_fault": "Відомі несправності сенсорів",
    "heuristic": "Евристики аналізу",
    "general": "Загальна інформація",
}


async def build_system_prompt(device_id: int) -> SystemPrompt:
    """Будує системний промпт, розділений на статичну (кешовану) і динамічну частини.

    Статична частина — опис пристрою, ролей (з порогами) і knowledge_notes — не
    змінюється між прогонами воркера, поки конфігурацію пристрою не відредагують.
    Динамічна частина — поточні значення сенсорів — змінюється щоразу.
    """
    snapshot = await get_device_snapshot(device_id)

    session = get_session()
    try:
        notes = session.query(KnowledgeNote).filter_by(device_type_id=snapshot["device_type_id"]).all()
    finally:
        session.close()

    static_lines = [
        "Ти технічний аналітик промислового обладнання. Твоя задача — оцінити поточний стан "
        "пристрою і виявити аномалії за наданими даними.",
        "",
        f"Пристрій: {snapshot['device_name']} (тип: {snapshot['device_type_name']}, ключ: {snapshot['device_key']})",
    ]

    by_kind: dict[str, list[str]] = {}
    for note in notes:
        by_kind.setdefault(note.kind, []).append(note.text)

    for kind, texts in by_kind.items():
        static_lines.append("")
        static_lines.append(f"{KIND_LABELS.get(kind, kind)}:")
        for text in texts:
            static_lines.append(f"- {text}")

    static_lines += [
        "",
        "Якщо для висновку потрібні деталі в часі (тренд, чи змінювалось значення), використай "
        "інструмент get_device_history для конкретної ролі (role_key зі списку показників нижче).",
        "Дай фінальний висновок українською: чи є аномалія, наскільки вона критична (норма/увага/критично), "
        "і коротке пояснення чому. Якщо дані вказують на несправність сенсора (а не реальну проблему "
        "обладнання) — прямо про це скажи.",
    ]

    dynamic_lines = ["Поточні показники:"]
    for r in snapshot["roles"]:
        flag = "" if r["available"] else "  [СЕНСОР НЕДОСТУПНИЙ]"
        config = f"  (пороги: {r['config']})" if r["config"] else ""
        dynamic_lines.append(
            f"- {r['label']} [{r['role_key']}] = {r['value']} {r['unit'] or ''}{config}{flag}".rstrip()
        )

    return SystemPrompt(static="\n".join(static_lines), dynamic="\n".join(dynamic_lines))
