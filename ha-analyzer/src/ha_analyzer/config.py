import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# Якщо MOCK_HA=true, ha_client не звертається до реального HA і замість цього
# читає/пише стан із локального JSON-фікстуру — для тестового флоу без живого HA.
MOCK_HA = os.environ.get("MOCK_HA", "false").lower() in ("1", "true", "yes")
MOCK_HA_STATE_PATH = os.environ.get(
    "MOCK_HA_STATE_PATH", str(Path(__file__).resolve().parents[2] / "data" / "mock_ha_state.json")
)

HA_URL = os.environ.get("HA_URL", "").rstrip("/")
HA_TOKEN = os.environ.get("HA_TOKEN", "")

# "anthropic" or "openai_compatible" (LM Studio, Ollama, OpenRouter, vLLM, ...)
MODEL_BACKEND = os.environ.get("MODEL_BACKEND", "openai_compatible")

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY")
ANTHROPIC_MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5")

OPENAI_COMPATIBLE_BASE_URL = os.environ.get("OPENAI_COMPATIBLE_BASE_URL", "http://localhost:1234/v1")
OPENAI_COMPATIBLE_API_KEY = os.environ.get("OPENAI_COMPATIBLE_API_KEY", "not-needed")
OPENAI_COMPATIBLE_MODEL = os.environ.get("OPENAI_COMPATIBLE_MODEL", "local-model")

ANALYSIS_INTERVAL_MINUTES = float(os.environ.get("ANALYSIS_INTERVAL_MINUTES", "60"))
MODEL_MAX_TOKENS = int(os.environ.get("MODEL_MAX_TOKENS", "4096"))

# Глобальний "рубильник": якщо true, rule engine НІКОЛИ не звертається до LLM-backend'а,
# навіть якщо конкретне TriggerRule має use_llm_analysis=True — спрацювання завжди йде
# шляхом готового шаблону (message_hint), без жодного мережевого виклику до моделі.
DISABLE_LLM_ANALYSIS = os.environ.get("DISABLE_LLM_ANALYSIS", "false").lower() in ("1", "true", "yes")

# Швидкий безкоштовний (без LLM) поллер, що звіряє показники проти TriggerRule.
RULE_CHECK_INTERVAL_SECONDS = float(os.environ.get("RULE_CHECK_INTERVAL_SECONDS", "60"))

# Додатковий канал сповіщень — власний Node-RED "Notify Guard" REST-сервіс
# (POST {url}/api/inbound/messages, тіло {bot_name, text, chat_id?, source, idempotency_key}).
# Дублює кожне сповіщення поряд з persistent_notification у HA, якщо увімкнено.
NOTIFY_GUARD_ENABLED = os.environ.get("NOTIFY_GUARD_ENABLED", "false").lower() in ("1", "true", "yes")
NOTIFY_GUARD_URL = os.environ.get("NOTIFY_GUARD_URL", "").rstrip("/")
NOTIFY_GUARD_BOT_NAME = os.environ.get("NOTIFY_GUARD_BOT_NAME", "")
NOTIFY_GUARD_CHAT_ID = os.environ.get("NOTIFY_GUARD_CHAT_ID", "")

# Локальна RAG-база вирішень інцидентів (fastembed + chromadb, без PyTorch —
# щоб можна було хостити там, де немає GPU/важких залежностей).
CHROMA_DB_PATH = os.environ.get(
    "CHROMA_DB_PATH", str(Path(__file__).resolve().parents[2] / "data" / "chroma")
)
EMBEDDING_MODEL_NAME = os.environ.get(
    "EMBEDDING_MODEL_NAME", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
)

# Control API — мережевий інтерфейс до конфігурування (типи пристроїв/ролі/trigger rules/
# пристрої/notify-guard/інциденти), яким користується тонкий MCP-клієнт (ha-analyzer-mcp/,
# окремий проєкт). Токен обов'язковий — без нього Control API не піднімається (див. api/app.py).
HA_ANALYZER_API_TOKEN = os.environ.get("HA_ANALYZER_API_TOKEN", "")
HA_ANALYZER_API_HOST = os.environ.get("HA_ANALYZER_API_HOST", "0.0.0.0")
HA_ANALYZER_API_PORT = int(os.environ.get("HA_ANALYZER_API_PORT", "8788"))
