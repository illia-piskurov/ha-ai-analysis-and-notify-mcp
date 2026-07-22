# ha-data-mcp

Тонкий MCP-сервер, що дає LLM-клієнту (Claude Desktop, Claude Code тощо) прямий доступ до даних Home Assistant через REST API — без встановлення кастомного HA-компонента.

## Навіщо окремий сервіс, а не HA-компонент

Кастомні компоненти HA живуть в одному Python-оточенні з ядром HA і легко ламаються при оновленні HA (спільні залежності). `ha-data-mcp` — повністю окрема програма, яка звертається до HA виключно через REST API (`HA_URL` + Long-Lived Access Token). Оновлення HA її не зачіпає; вона взагалі не обов'язково має бути на тій самій машині.

## Архітектура

Мінімалістичний шар без бізнес-логіки — просто прокидає HA REST API як MCP tools:

```
src/ha_data_mcp/
├── config.py     # читає HA_URL / HA_TOKEN з .env
├── ha_client.py  # httpx-клієнт до HA REST API (states, history, services)
├── server.py     # FastMCP-сервер: реєструє tools, транспорт stdio
└── __init__.py   # entry point (main)
```

Транспорт — `stdio` (як і очікує Claude Desktop/Code при підключенні як локальний MCP-сервер, через `.mcp.json`).

## MCP tools

| Tool | Опис |
|---|---|
| `list_entities(domain?, name_contains?)` | Список усіх сутностей HA (не тільки voice-exposed), з фільтром за доменом (`sensor`, `climate`, ...) і/або підрядком у id/friendly_name. |
| `get_state(entity_id)` | Поточний стан і атрибути однієї сутності. |
| `get_history(entity_id, hours_back=24)` | Історія значень однієї сутності за останні N годин. |
| `get_multi_history(entity_ids, hours_back=24)` | Історія кількох сутностей одразу (для кореляційного аналізу, напр. температура компресора + погода). |
| `call_service(domain, service, entity_id?, data?)` | Виклик довільного сервісу HA (напр. `notify`/`persistent_notification`). |

## Встановлення й запуск

Потрібен [uv](https://docs.astral.sh/uv/).

1. Створіть `.env` в корені `ha-data-mcp/`:
   ```
   HA_URL=http://<ip-адреса-HA>:8123
   HA_TOKEN=<Long-Lived Access Token з профілю користувача HA>
   ```
   Long-Lived Access Token створюється в HA: Профіль → Безпека → Довгострокові токени доступу.

2. Встановіть залежності:
   ```bash
   uv sync
   ```

3. Перевірка вручну (опціонально):
   ```bash
   uv run python -m ha_data_mcp.server
   ```
   Сервер підніметься і чекатиме stdio-запитів — це нормально, самостійно він нічого не виводить.

## Підключення як MCP-сервер

У корені репозиторію (`ha-mcp/.mcp.json`) сервер реєструється так:

```json
{
  "mcpServers": {
    "ha-data": {
      "command": "uv",
      "args": ["run", "--directory", "ha-data-mcp", "ha-data-mcp"],
      "env": {}
    }
  }
}
```

Після перезапуску Claude Code/Desktop tools стають доступні як `mcp__ha-data__*` (наприклад, `mcp__ha-data__get_state`).

## Приклади використання (через LLM-клієнта)

- «Покажи всі сутності з "Gen1" в назві» → `list_entities(name_contains="Gen1")`
- «Який зараз стан датчика t° вихідного теплоносія?» → `get_state("sensor.xxx")`
- «Побудуй тренд температури охолодження за добу» → `get_history("sensor.coolant_temp", hours_back=24)`
- «Чи корелює зростання температури компресора з погодою?» → `get_multi_history(["sensor.compressor_temp", "sensor.outdoor_temp"], hours_back=48)`

## Відомі особливості даних (реальне обладнання)

Деякі сенсори Gen1 (`coolant_temperature`, `oil_pressure`, `fuel_rate`) через збій зв'язку по Modbus/контролеру іноді повертають значення int32-overflow (`2147483648` = 2^31, або кратні: `21474836.48`, `214748364.8`). Це не реальні фізичні значення, а ознака втрати зв'язку з сенсором. `ha-data-mcp` віддає ці значення як є (сирі дані) — розпізнавання й інтерпретація такого known fault відбувається на рівні `ha-analyzer` (knowledge_notes), а не тут.
