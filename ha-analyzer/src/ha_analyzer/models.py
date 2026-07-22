from datetime import datetime

from sqlalchemy import Boolean, Float, ForeignKey, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class DeviceType(Base):
    __tablename__ = "device_types"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)

    roles: Mapped[list["DeviceTypeRole"]] = relationship(back_populates="device_type", cascade="all, delete-orphan")
    knowledge_notes: Mapped[list["KnowledgeNote"]] = relationship(back_populates="device_type", cascade="all, delete-orphan")
    trigger_rules: Mapped[list["TriggerRule"]] = relationship(back_populates="device_type", cascade="all, delete-orphan")
    devices: Mapped[list["Device"]] = relationship(back_populates="device_type")


class DeviceTypeRole(Base):
    __tablename__ = "device_type_roles"
    __table_args__ = (UniqueConstraint("device_type_id", "role_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    device_type_id: Mapped[int] = mapped_column(ForeignKey("device_types.id"), nullable=False)
    role_key: Mapped[str] = mapped_column(String, nullable=False)
    label: Mapped[str] = mapped_column(String, nullable=False)
    unit: Mapped[str | None] = mapped_column(String)
    data_type: Mapped[str] = mapped_column(String, nullable=False)  # numeric | binary | enum | text
    config_json: Mapped[dict | None] = mapped_column(JSON)

    device_type: Mapped[DeviceType] = relationship(back_populates="roles")
    bindings: Mapped[list["DeviceRoleBinding"]] = relationship(back_populates="device_type_role", cascade="all, delete-orphan")


class KnowledgeNote(Base):
    __tablename__ = "knowledge_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    device_type_id: Mapped[int] = mapped_column(ForeignKey("device_types.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False)  # heuristic | known_fault | general
    text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)

    device_type: Mapped[DeviceType] = relationship(back_populates="knowledge_notes")


class TriggerRule(Base):
    """Виконуване правило моніторингу: перевіряється в коді на кожному швидкому тику
    (rule_engine.py), без виклику моделі. Модель викликається лише коли правило
    спрацювало — для фільтрації known_fault і написання тексту сповіщення."""

    __tablename__ = "trigger_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    device_type_id: Mapped[int] = mapped_column(ForeignKey("device_types.id"), nullable=False)
    role_key: Mapped[str] = mapped_column(String, nullable=False)
    condition: Mapped[str] = mapped_column(String, nullable=False)  # above | below | stuck_equals
    threshold: Mapped[float | None] = mapped_column(Float)
    stuck_value: Mapped[str | None] = mapped_column(String)
    guard_role_key: Mapped[str | None] = mapped_column(String)
    guard_value: Mapped[str | None] = mapped_column(String)
    sustained_minutes: Mapped[float] = mapped_column(Float, default=0)
    cooldown_minutes: Mapped[float] = mapped_column(Float, default=60)
    severity: Mapped[str] = mapped_column(String, default="warning")
    message_hint: Mapped[str] = mapped_column(Text, nullable=False)
    # Основний шлях — False: message_hint це готовий шаблон нотифікації (плейсхолдери
    # {device_name}/{role_key}/{value}/{threshold}/{stuck_value}), рендериться в коді,
    # без жодного виклику моделі. True — опційна ескалація до LLM для правил, де сама
    # модель (при створенні правила) вирішила, що потрібен нюансований аналіз (напр.
    # історія/тренд), а не проста заготовка тексту.
    use_llm_analysis: Mapped[bool] = mapped_column(Boolean, default=False)

    device_type: Mapped[DeviceType] = relationship(back_populates="trigger_rules")
    states: Mapped[list["RuleTriggerState"]] = relationship(back_populates="trigger_rule", cascade="all, delete-orphan")


class RuleTriggerState(Base):
    """Стан спрацювання правила для конкретного пристрою — скільки часу умова триває
    і коли востаннє ескалювали до моделі (для sustained_minutes/cooldown_minutes)."""

    __tablename__ = "rule_trigger_states"
    __table_args__ = (UniqueConstraint("device_id", "trigger_rule_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), nullable=False)
    trigger_rule_id: Mapped[int] = mapped_column(ForeignKey("trigger_rules.id"), nullable=False)
    condition_since: Mapped[datetime | None] = mapped_column()
    last_escalated_at: Mapped[datetime | None] = mapped_column()

    trigger_rule: Mapped[TriggerRule] = relationship(back_populates="states")


class Incident(Base):
    """Запис про надіслане сповіщення про аномалію — номер, що видно користувачу в тексті
    сповіщення. Коли проблему вирішено, resolution_text заповнюється через MCP tool
    resolve_incident і індексується в RAG-базу (rag.py) для майбутнього семантичного пошуку."""

    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), nullable=False)
    trigger_rule_id: Mapped[int | None] = mapped_column(ForeignKey("trigger_rules.id"))
    severity: Mapped[str] = mapped_column(String, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column()
    resolution_text: Mapped[str | None] = mapped_column(Text)

    device: Mapped["Device"] = relationship()


class AppSetting(Base):
    """Проста key-value конфігурація, що змінюється через MCP-розмову (а не .env),
    напр. NOTIFY_GUARD_* — щоб бота/чат можна було переналаштувати без рестарту."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class Device(Base):
    __tablename__ = "devices"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String, unique=True, nullable=False)
    device_type_id: Mapped[int] = mapped_column(ForeignKey("device_types.id"), nullable=False)
    name: Mapped[str] = mapped_column(String, nullable=False)
    ha_area: Mapped[str | None] = mapped_column(String)

    device_type: Mapped[DeviceType] = relationship(back_populates="devices")
    role_bindings: Mapped[list["DeviceRoleBinding"]] = relationship(back_populates="device", cascade="all, delete-orphan")


class DeviceRoleBinding(Base):
    __tablename__ = "device_role_bindings"
    __table_args__ = (UniqueConstraint("device_id", "device_type_role_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    device_id: Mapped[int] = mapped_column(ForeignKey("devices.id"), nullable=False)
    device_type_role_id: Mapped[int] = mapped_column(ForeignKey("device_type_roles.id"), nullable=False)
    entity_id: Mapped[str] = mapped_column(String, nullable=False)

    device: Mapped[Device] = relationship(back_populates="role_bindings")
    device_type_role: Mapped[DeviceTypeRole] = relationship(back_populates="bindings")
