# ha-analyzer

Сервіс, який моделює знання про обладнання (генератори, компресори тощо) та реагує на аномалії в його показниках з Home Assistant, використовуючи LLM (хмарну — Claude, або локальну — будь-яку OpenAI-сумісну: LM Studio, Ollama, OpenRouter, vLLM).

Ключова архітектурна ідея: **дешева детекція в коді + дорога інтерпретація LLM тільки коли щось реально спрацювало**. Швидкий поллер (`rule_engine.py`) щохвилини звіряє показники проти виконуваних `TriggerRule` — без жодного виклику моделі. Модель викликається лише в момент спрацювання правила, і потрібна для двох речей: (а) відфільтрувати відомі баги сенсора (`known_fault`) від реальної аварії, і (б) написати якісний текст сповіщення та викликати `notify_anomaly`. Окремо лишається повільніший періодичний огляд (`scheduler.py`) для нюансів (тренди тощо), які важко звести до простого порогу.

## Архітектура

```
src/ha_analyzer/
├── config.py              # усі налаштування, читає .env
├── db.py                  # SQLAlchemy engine/session, SQLite
├── models.py              # ORM: DeviceType, DeviceTypeRole, KnowledgeNote, TriggerRule, RuleTriggerState,
│                           #      Device, DeviceRoleBinding
├── ha_client.py           # HA REST client; у режимі MOCK_HA=true делегує в mock_ha.py
├── mock_ha.py             # файловий (JSON) мок HA REST API — для тестового флоу без живого HA
├── scenarios.py           # іменовані тестові сценарії поверх mock_ha (sensor_overflow, load_stuck_zero, ...)
├── seed.py                # сідить device types "generator"/"compressor" з ролями, knowledge notes й trigger rules
├── cli.py                 # єдина точка входу: web / seed / worker / mock-* / analyze-once / check-once
├── service.py              # бізнес-логіка конфігурування (типи пристроїв, ролі, trigger rules, інциденти, ...)
├── api/app.py              # Control API — авторизований HTTP/JSON доступ до service.py, для MCP-клієнта
├── web/                   # FastAPI + Jinja2 — read-only viewer бази (без форм створення/редагування)
└── analysis/
    ├── snapshot.py         # знімок поточних значень усіх прив'язаних ролей пристрою (1 HTTP-виклик)
    ├── known_fault.py      # is_sensor_fault_value() — код-версія розпізнавання int32-overflow
    ├── rule_engine.py      # швидкий поллер: звіряє TriggerRule проти знімку, ескалує до моделі при спрацюванні
    ├── prompt_builder.py   # будує системний промпт (static/dynamic) зі знімку + knowledge_notes
    ├── tools.py            # визначення MCP-подібних tools для agentic-циклу: get_device_history, notify_anomaly
    ├── loop.py             # agentic tool-use цикл: analyze_device (періодичний) і analyze_triggered_device (по правилу)
    ├── alerting.py         # відправка сповіщення: persistent_notification у HA + опційно Notify Guard REST
    ├── scheduler.py        # запускає паралельно rule_engine (швидко) і повільний періодичний огляд
    ├── backend_factory.py  # вибір бекенда моделі за MODEL_BACKEND
    └── model_backends/
        ├── base.py                      # Message/ToolCall/SystemPrompt/ModelResponse, абстрактний ModelBackend
        ├── anthropic_backend.py         # нативний Anthropic SDK (+ prompt caching статичної частини промпту)
        └── openai_compatible_backend.py # /v1/chat/completions — LM Studio, Ollama, OpenRouter, vLLM
```

### Модель даних знань

```
DeviceType (напр. "generator")
 ├─ DeviceTypeRole (напр. "coolant_temp", config_json: {normal_range, warn_above, critical_below, ...})
 ├─ KnowledgeNote (kind: heuristic | known_fault | general — текст, що йде прямо в системний промпт)
 ├─ TriggerRule (виконуване правило: role_key, condition above/below/stuck_equals, threshold/stuck_value,
 │               опційний guard_role_key/guard_value, sustained_minutes, cooldown_minutes, severity)
 └─ Device (конкретний екземпляр, напр. "generator_1")
     ├─ DeviceRoleBinding (role_key → конкретний entity_id в HA)
     └─ RuleTriggerState (на пару Device+TriggerRule: відколи умова триває, коли востаннє ескалювали)
```

`heuristic` / `known_fault` / `general` — текст для моделі (як і раніше). `TriggerRule` — те саме, але як **виконуваний код**: перевіряється в `rule_engine.py` без токенів, і саме його спрацювання є приводом викликати модель.

### Потоки аналізу (`loop.py`)

**Швидкий (основний) — по спрацюванню правила:**
1. `rule_engine.run_rule_engine_forever()` кожні `RULE_CHECK_INTERVAL_SECONDS` бере знімок (`get_device_snapshot`, 1 HTTP-виклик, без LLM) і звіряє проти всіх `TriggerRule` типу пристрою.
2. `is_sensor_fault_value()` (`known_fault.py`) відсіює значення-артефакти (int32 overflow) ще до перевірки порогу — правило на них не спрацьовує.
3. Якщо умова виконана, тримається безперервно ≥ `sustained_minutes`, і минув `cooldown_minutes` з останньої ескалації — правило ескалує. Два шляхи, вибираються прапорцем `TriggerRule.use_llm_analysis` (задається при створенні правила через `add_trigger_rule`):
   - **`use_llm_analysis=False` (за замовчуванням, основний шлях)** — `message_hint` рендериться як готовий шаблон нотифікації (плейсхолдери `{device_name}`/`{role_key}`/`{value}`/`{threshold}`/`{stuck_value}`) і надсилається напряму кодом (`send_alert`). Жодного виклику моделі — нуль токенів на спрацювання, скільки б правил/пристроїв не було.
   - **`use_llm_analysis=True` (опційна ескалація)** — викликається `analyze_triggered_device(...)`: той самий agentic-цикл і tools (`get_device_history`, `notify_anomaly`), стартовий промпт вказує моделі на спрацьоване правило й поточне значення. Модель або підтверджує аномалію і викликає `notify_anomaly` з якісним текстом, або пояснює, чому це хибне спрацювання, і мовчить. Використовується для правил, де сама модель (при їх створенні через MCP-розмову) вирішила, що потрібен нюансований аналіз (тренд/історія, неоднозначний known_fault) — а не для типового порогу.

**Повільний (страховий) — по розкладу:**
`scheduler.run_all_devices()` кожні `ANALYSIS_INTERVAL_MINUTES` (типово рідше за rule engine) прогонює повний `analyze_device()` — той самий цикл, але без прив'язки до конкретного правила, для нюансів поза явними порогами.

Обидва потоки переюзають `build_system_prompt(device_id)` (static/dynamic split, кешується на Anthropic-бекенді) і той самий набір tools — дублювання логіки циклу винесено в приватний `_run_agentic_loop()` у `loop.py`.

**Глобальний рубильник `DISABLE_LLM_ANALYSIS=true` (`.env`)** — вимикає обидва шляхи виклику моделі
одночасно: періодичний `run_all_devices()` пропускається повністю, а правила з
`use_llm_analysis=True` теж falls back на шаблонну нотифікацію (`_render_template`/`send_alert`)
замість `analyze_triggered_device`. Rule engine (пороги, sustained/cooldown, шаблонні сповіщення,
Notify Guard) продовжує працювати як завжди — вимикається тільки звернення до LLM. Корисно, якщо
хочеш систему моніторингу без жодного мережевого виклику до моделі (і без вимоги мати валідний
`ANTHROPIC_API_KEY`/ендпоінт узагалі).

## Сповіщення (`alerting.py`)

Кожне сповіщення (і зі шляху-шаблону, і зі шляху через LLM/`notify_anomaly`) іде через `send_alert(device_name, verdict)`, який дублює в обидва канали:

1. **HA `persistent_notification.create`** — завжди, стандартний HA-сервіс (`POST /api/services/persistent_notification/create`), картка в UI HA. Помилка виклику лише логується, не валить аналіз.
2. **Notify Guard** — власний Node-RED REST-сервіс (`POST {NOTIFY_GUARD_URL}/api/inbound/messages`, тіло `{bot_name, text, chat_id?, source: "ha_analyzer", idempotency_key}`), напр. для Telegram-бота. `idempotency_key` будується як `ha_analyzer-{device_name}-{хвилина}` — той самий принцип дедуплікації "джерело-топік-хвилина", що й дефолт у самому Node-RED subflow. Якщо вимкнено або не сконфігуровано — тихо пропускається (з попередженням в лог, якщо увімкнено, але без bot_name).

   `NOTIFY_GUARD_URL` — інфраструктурне налаштування, лише в `.env` (адреса Node-RED сервісу не змінюється в розмові). А `enabled`/`bot_name`/`chat_id` — конфігуруються двома способами:
   - `.env` (`NOTIFY_GUARD_ENABLED`/`NOTIFY_GUARD_BOT_NAME`/`NOTIFY_GUARD_CHAT_ID`) — дефолти на старті;
   - **розмовою** через `ha-analyzer-config` MCP tools `configure_notify_guard(bot_name=..., chat_id=..., enabled=...)` / `get_notify_guard_config()` — зберігається в БД (`AppSetting`) і має пріоритет над `.env`, змінюється без рестарту сервісу. Кажеш "додай сповіщення в бот X, чат Y" — модель викликає `configure_notify_guard` напряму.

## Інциденти та база вирішень (RAG) — `models.Incident`, `analysis/rag.py`

Кожне реальне сповіщення про аномалію (обидва шляхи — шаблон і LLM/`notify_anomaly`; **не** внутрішні алерти воркера типу health-watchdog) заводить рядок `Incident` (`device_id`, `trigger_rule_id`, `severity`, `message`, `created_at`) і **префіксує текст сповіщення номером**, напр. `[#42] Рівень палива критично низький...` — цей номер видно і в HA, і в Notify Guard.

Коли проблему вирішено — розмовою з `ha-analyzer-config` MCP:
- `list_open_incidents()` — показати ще не вирішені інциденти (якщо номер загубився).
- `resolve_incident(incident_id, resolution_text)` — записує `resolved_at`/`resolution_text` і індексує пару "проблема → вирішення" в локальну векторну базу.
- `find_similar_resolutions(query)` — ручна перевірка семантичного пошуку в розмові.

**Векторна база:** [fastembed](https://github.com/qdrant/fastembed) (ONNX runtime, без PyTorch — свідомий вибір, щоб систему можна було хостити там, де немає GPU/важких залежностей) + [chromadb](https://www.trychroma.com/) `PersistentClient` (директорія на диску, `CHROMA_DB_PATH`, без окремого сервера). Модель embeddings — `EMBEDDING_MODEL_NAME` (за замовчуванням `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, ~220МБ, мультимовна — розуміє українську). Перший реальний виклик (`index_resolution`/`search_resolutions`) одноразово завантажує ваги моделі з HuggingFace Hub і кешує локально — потрібен інтернет при першому використанні.

**Для моделі аналізу:** агентний цикл (`_run_agentic_loop` у `loop.py`) має інструмент `search_similar_incidents(query)` — модель сама може перевірити під час аналізу, чи ця аномалія вже траплялась і чи є занотоване вирішення, і врахувати це в тексті `notify_anomaly`.

**Перевірка тестовим флоу (без токенів, окрім самого resolve/search):**

```bash
uv run python -m ha_analyzer.cli mock-scenario low_fuel
uv run python -m ha_analyzer.cli trigger-once generator_mock     # реально ескалує -> Incident #N
uv run python -m ha_analyzer.cli list-incidents                  # побачити номер N
uv run python -m ha_analyzer.cli resolve-incident N "долили паливо, датчик справний"
uv run python -m ha_analyzer.cli search-incidents "генератор скоро закінчиться паливо"  # знаходить #N
```

## Health-check воркера (`analysis/health.py`)

Швидкий rule engine і повільний scheduler кожен свій тик пишуть "heartbeat" (timestamp у `AppSetting`, той самий key-value механізм, що й у notify_guard-конфігу) — незалежно від того, чи тик пройшов успішно, чи впав з винятком (обидва цикли обгортають свою роботу в `try/except`). Тому застиглий heartbeat означає, що сам цикл/процес завис чи впав повністю (напр. необроблений виняток поза `try`, OOM), а не що один тик мав дрібну помилку.

`run_health_watchdog()` працює паралельно з rule engine у `cli worker` (через `asyncio.gather`, `scheduler.py`) і кожні `RULE_CHECK_INTERVAL_SECONDS` перевіряє обидва heartbeat на застарілість (поріг — 3× очікуваного інтервалу відповідного циклу). Якщо застарів — шле сповіщення (`send_alert`, той самий подвійний канал HA+Notify Guard) з власним 30-хвилинним кулдауном, щоб не спамити.

Ручна діагностика без токенів: `cli.py health` — друкує вік обох heartbeat'ів і статус (`ok`/`STALE`/"ще не запускався").

## Тести

`uv add --dev` вже додав `pytest`/`pytest-asyncio` як dev-залежності. Запуск: `uv run pytest` (з кореня `ha-analyzer/`). Тести піднімають окрему тимчасову SQLite-БД (`tests/conftest.py` виставляє `HA_ANALYZER_DB`/`MOCK_HA=true` до першого імпорту `ha_analyzer`, автоматично перестворюють схему між тестами) — не чіпають реальну `data/ha_analyzer.db` і не роблять живих HTTP-викликів (усе через `MOCK_HA` або `monkeypatch`).

Покриття: `is_sensor_fault_value` (`test_known_fault.py`), `_condition_met`/`check_device` — sustained/cooldown/шаблон-vs-LLM шляхи і регресійний тест на баг з `available=False` (`test_rule_engine.py`), `AppSetting` round-trip (`test_settings.py`), пріоритет БД над `.env` для notify_guard і скіп HTTP при вимкненому/недоналаштованому боті (`test_alerting.py`), heartbeat/watchdog-кулдаун (`test_health.py`), створення `Incident` при сповіщенні / `list_open_incidents` / `resolve_incident` (`test_incidents.py`), індексація й пошук у RAG-базі (`test_rag.py`, embeddings замокані на детерміновану функцію — реальна модель у тестах не завантажується).

## Провайдер-агностичний бекенд моделі

`MODEL_BACKEND` в `.env`:

- `anthropic` — нативний Claude (`ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`).
- `openai_compatible` (за замовчуванням) — будь-який `/v1/chat/completions`-сумісний ендпоінт: LM Studio, Ollama, OpenRouter, vLLM. Налаштовується через `OPENAI_COMPATIBLE_BASE_URL` / `OPENAI_COMPATIBLE_API_KEY` / `OPENAI_COMPATIBLE_MODEL`.

`MODEL_MAX_TOKENS` (за замовчуванням 4096) — явний ліміт токенів відповіді для обох бекендів; без нього LM Studio застосовує власний дефолт, і Anthropic SDK потребує обов'язкового значення.

## Встановлення

Потрібен [uv](https://docs.astral.sh/uv/).

```bash
uv sync
```

## Змінні оточення (`.env`)

Скопіюйте `.env.example` → `.env` і заповніть:

```dotenv
HA_URL=http://homeassistant.local:8123
HA_TOKEN=your_long_lived_access_token

# anthropic | openai_compatible
MODEL_BACKEND=openai_compatible

ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=claude-sonnet-5

# LM Studio за замовчуванням; підходить також для Ollama/OpenRouter/vLLM — змінити base_url
OPENAI_COMPATIBLE_BASE_URL=http://localhost:1234/v1
OPENAI_COMPATIBLE_API_KEY=not-needed
OPENAI_COMPATIBLE_MODEL=local-model

ANALYSIS_INTERVAL_MINUTES=60
MODEL_MAX_TOKENS=4096

# Швидкий поллер trigger rules (без LLM), секунди
RULE_CHECK_INTERVAL_SECONDS=60

# Control API для тонкого MCP-клієнта (ha-analyzer-mcp/) — обов'язковий токен
HA_ANALYZER_API_TOKEN=
HA_ANALYZER_API_HOST=0.0.0.0
HA_ANALYZER_API_PORT=8788

# Тестовий флоу (mock HA) — детальніше нижче
MOCK_HA=false
```

## Команди (`cli.py`)

Усі команди: `uv run python -m ha_analyzer.cli <command>` (або `uv run ha-analyzer <command>`, якщо встановлено як скрипт).

| Команда | Опис |
|---|---|
| `web` | Піднімає read-only viewer (FastAPI+Jinja2) на `http://127.0.0.1:8787`. |
| `seed` | Сідить БД типами пристроїв "generator"/"compressor" з ролями, knowledge notes й trigger rules (ідемпотентно — пропускає, якщо вже є). |
| `worker` | Запускає паралельно швидкий rule engine (`RULE_CHECK_INTERVAL_SECONDS`) і повільний періодичний огляд (`ANALYSIS_INTERVAL_MINUTES`) — прод-режим. |
| `mock-setup` | Створює/знаходить тестовий пристрій `generator_mock`, прив'язаний до мок-сутностей (для тестового флоу). |
| `mock-scenario <name>` | Застосовує іменований тестовий сценарій до мок-стану (`normal`, `sensor_overflow`, `load_stuck_zero`, `low_fuel`, `coolant_rising_flat_load`). |
| `mock-set <entity_id> <state> [unit]` | Точково виставити стан однієї мок-сутності вручну. |
| `analyze-once <device_key>` | Одноразово прогнати повний agentic-аналіз (`analyze_device`) для одного пристрою й вивести виклики інструментів, сповіщення та фінальний вердикт. |
| `check-once <device_key>` | Одноразово прогнати тільки перевірку trigger rules (`dry_run=True`, без виклику моделі) — показує, яке правило спрацювало, чи набрався `sustained_minutes`, чи в кулдауні. Дешевий дебаг без токенів. |
| `health` | Показує вік heartbeat'ів `rule_engine`/`scheduler` і статус (`ok`/`STALE`) — чи живий воркер (див. розділ "Health-check воркера"). |
| `trigger-once <device_key>` | На відміну від `check-once` — реально ескалує (`dry_run=False`): шаблон-шлях шле сповіщення й заводить `Incident`, LLM-шлях реально викликає модель. Для тестового флоу "спрацювало → resolve-incident → search-incidents". |
| `list-incidents` | Список ще не вирішених інцидентів. |
| `resolve-incident <id> <text>` | Позначити інцидент вирішеним і проіндексувати вирішення в RAG-базу. |
| `search-incidents <query>` | Семантичний пошук по вже вирішених інцидентах — перевірити вручну, чи RAG-база повертає корисне. |

### Прод: живий Home Assistant

```dotenv
MOCK_HA=false
HA_URL=http://192.168.100.10:8123/
HA_TOKEN=<токен>
MODEL_BACKEND=anthropic   # або openai_compatible з реальним локальним/хмарним ендпоінтом
```

```bash
uv run python -m ha_analyzer.cli seed        # один раз, на порожній БД
uv run python -m ha_analyzer.cli web         # адмінка — створити типи/ролі/пристрої/прив'язки
uv run python -m ha_analyzer.cli worker      # фоновий цикл аналізу
```

### Тестування: мок Home Assistant (без живого HA)

`MOCK_HA=true` перемикає `ha_client` на файловий мок (`data/mock_ha_state.json`) — жодних звернень до реального HA. Дозволяє відтворювано перевіряти, як модель (особливо локальна) використовує tools і викликає `notify_anomaly`.

```bash
export MOCK_HA=true
export MODEL_BACKEND=openai_compatible
export OPENAI_COMPATIBLE_BASE_URL="http://<host>:<port>/v1"
export OPENAI_COMPATIBLE_API_KEY="-"
export OPENAI_COMPATIBLE_MODEL="<назва моделі>"

uv run python -m ha_analyzer.cli mock-setup
uv run python -m ha_analyzer.cli mock-scenario load_stuck_zero
uv run python -m ha_analyzer.cli analyze-once generator_mock
```

Готовий скрипт `run_scenarios.sh` прожене всі 5 сценаріїв підряд і виведе результат (виклики tools + сповіщення + вердикт для кожного).

Доступні сценарії:

| Сценарій | Що симулює | Очікувана поведінка моделі |
|---|---|---|
| `normal` | усі показники в нормі | без сповіщення |
| `sensor_overflow` | `coolant_temp`/`oil_pressure` = int32-overflow значення | розпізнати як known_fault сенсора, НЕ сповіщати про "критичний перегрів" |
| `load_stuck_zero` | `running=on`, `load_percentage=0%` протягом ~20 хв історії | запросити історію, викликати `notify_anomaly(severity="warning")` |
| `low_fuel` | `fuel_level` нижче порогу | розпізнати низький рівень палива |
| `coolant_rising_flat_load` | `coolant_temp` зростає протягом годин при стабільному навантаженні | запросити історію, помітити тренд, сповістити про проблему охолодження |

## Control API (`api/app.py`) — мережевий доступ до конфігурування

Уся бізнес-логіка конфігурування (типи пристроїв, ролі, знання, trigger rules, пристрої, прив'язки,
notify-guard, інциденти) живе в `service.py` і виставляється як авторизований HTTP/JSON API —
`api/app.py`. Це навмисне архітектурне рішення: замість форм у вебці, конфігурація відбувається
розмовою з LLM-клієнтом, а MCP-сервер (окремий проєкт **[ha-analyzer-mcp](../ha-analyzer-mcp/README.md)**)
запускається локально на машині користувача й ходить сюди по мережі — БД і worker лишаються тільки
на сервері, MCP-процес не потребує прямого доступу до файлів.

- **Піднімається разом з `worker`** (`cli worker`) — той самий asyncio-процес, окремий systemd-юніт не потрібен.
- **Auth:** обов'язковий `Authorization: Bearer <HA_ANALYZER_API_TOKEN>` на кожному ендпоінті; без токена в `.env` API відповідає 500 на будь-який запит (свідомо — краще голосно зламатись, ніж мовчки лишитись відкритим).
- **Порт:** `HA_ANALYZER_API_PORT` (за замовчуванням `8788`, відмінний від 8787 у read-only вебки).
- **Ендпоінти** — по одному на кожен колишній MCP tool (`POST /device-types`, `POST /device-types/{key}/roles`, `POST /device-types/{key}/trigger-rules`, `GET/POST /devices`, `POST /devices/{key}/bindings`, `GET /entities/search`, `GET/POST /settings/notify-guard`, `GET /incidents/open`, `POST /incidents/{id}/resolve`, `GET /incidents/search`, тощо) — повний список у `api/app.py`.

Сам набір **можливостей** (що саме можна сконфігурувати) не змінився — лише переїхав з
прямого MCP-виклику ORM у HTTP-виклик до цього API. Детальний опис tools (з докстрінгами, які
бачить модель) — у [ha-analyzer-mcp/README.md](../ha-analyzer-mcp/README.md).

## Вебка (`cli.py web`) — read-only viewer

FastAPI + Jinja2, `http://127.0.0.1:8787`, окремий процес від Control API. Тільки перегляд: типи пристроїв з ролями/знаннями/trigger rules, пристрої з прив'язками ролей до `entity_id`. Жодних форм створення/редагування — вебка існує лише щоб людина могла подивитись поточний стан бази; весь запис — через Control API / MCP (вище).

## Підсумок по локальних моделях (тестовано через LM Studio, той самий OpenAI-сумісний ендпоінт)

| Модель | Tool-calling | Якість вердиктів | Відомі проблеми |
|---|---|---|---|
| `qwen3.5-9b` | ✅ нативний | добра | до фіксу max_tokens — обривала відповіді на півслові |
| `qwen3.5-4b` | ✅ нативний | 4/5 сценаріїв правильно | зациклюється в повторенні одного абзацу на невизначеному сценарії (`low_fuel`) — не лікується підняттям `max_tokens`, це патологія генерації малої моделі |
| `ministral-3-8b` | ✅ нативний (зрідка забуває обов'язковий аргумент tool, але сама виправляється наступним викликом) | 4/5 сценаріїв правильно | занадто консервативна: правильно розпізнає тренд (`coolant_rising_flat_load`), але не завжди вирішує викликати `notify_anomaly` |
| `gemma-4-e4b` | ❌ (до фіксу tool-parsing) → ✅ після фіксу | 4/5 сценаріїв правильно | на `low_fuel` схильна зависати й просити підтвердження в користувача замість автономного рішення |

Загальні висновки:

- **`max_tokens` не панацея**: обриви відповідей на півслові лікуються явним `MODEL_MAX_TOKENS`, але зациклення повторів у малих моделях — окрема проблема генерації (потрібен `repetition_penalty`/`presence_penalty` на стороні LM Studio, а не зміна ліміту токенів).
- Усі протестовані моделі коректно розпізнають `known_fault` (int32 overflow) і не піднімають хибну тривогу через нього — knowledge_notes працюють як задумано незалежно від бекенда.
- Найскладніший сценарій для малих моделей — межові/неоднозначні пороги (низький, але не критичний рівень палива): тут моделі або зациклюються, або занадто консервативні, або занадто нерішучі.
