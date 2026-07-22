# ha-analyzer-mcp

Тонкий MCP-сервер, що дає LLM-клієнту (Claude Desktop, Claude Code тощо) розмовний доступ до
конфігурування `ha-analyzer` — типів пристроїв, ролей, знань, trigger rules, пристроїв,
прив'язок, Notify Guard, інцидентів/RAG-бази вирішень.

## Навіщо окремий проєкт, а не частина `ha-analyzer`

`ha-analyzer` — це сервіс, що володіє БД (`data/ha_analyzer.db`) і RAG-базою (`data/chroma/`) і
крутить постійний `worker` (rule engine + scheduler). Він зазвичай живе на віддаленому сервері
(напр. Proxmox LXC), а MCP-сервер має запускатись **локально** на машині користувача (Claude
Desktop/Code спавнить його як підпроцес через stdio). Якщо MCP-сервер імпортує БД напряму — він
або мусить бути на тій самій машині, що й сервіс (незручно для віддаленого деплою), або доводиться
городити SSH-тунелі для stdio (крихко, не масштабується на кількох клієнтів).

Натомість `ha-analyzer-mcp` — це `httpx`-клієнт до **Control API** `ha-analyzer` (`api/app.py`,
піднімається разом з `worker`), автентифікований Bearer-токеном. Жодного `sqlalchemy`/`chromadb`/
`fastembed` в залежностях — тільки `httpx` і `mcp[cli]`, легкий і швидкий локальний install.

## Архітектура

```
src/ha_analyzer_mcp/
├── config.py   # читає HA_ANALYZER_API_URL / HA_ANALYZER_API_TOKEN з .env
├── client.py   # httpx-обгортка над Control API (Bearer-auth, мапить помилки в ApiError)
├── server.py   # FastMCP-сервер: ті самі tools, що раніше були в ha-analyzer/analyzer_mcp.py,
│               # тепер — тонкі виклики client.py замість прямого доступу до ORM
└── __init__.py # entry point (main)
```

Транспорт — `stdio` (Claude Desktop/Code запускає це локально), але сам процес нічого не тримає
локально — усі дані живуть на сервері, за Control API.

## MCP tools

Той самий набір, що раніше був у `ha-analyzer/analyzer_mcp.py`:

| Розділ | Tools |
|---|---|
| Типи пристроїв | `list_device_types`, `create_device_type`, `add_role`, `delete_role`, `add_knowledge_note`, `delete_knowledge_note` |
| Trigger rules | `add_trigger_rule`, `list_trigger_rules`, `delete_trigger_rule` |
| Пристрої | `list_devices`, `create_device`, `bind_role`, `search_entities` |
| Notify Guard | `configure_notify_guard`, `get_notify_guard_config` |
| Інциденти / RAG | `list_open_incidents`, `resolve_incident`, `find_similar_resolutions` |

Докладний опис кожного tool — у докстрінгах `server.py` (той самий текст, що модель бачить у
розмові) і в [ha-analyzer/README.md](../ha-analyzer/README.md).

## Встановлення й налаштування

Потрібен [uv](https://docs.astral.sh/uv/).

1. `.env` в корені `ha-analyzer-mcp/`:
   ```dotenv
   HA_ANALYZER_API_URL=http://<ip-адреса-сервера-з-ha-analyzer>:8788
   HA_ANALYZER_API_TOKEN=<той самий токен, що HA_ANALYZER_API_TOKEN на сервері>
   ```
2. `uv sync`

Якщо `ha-analyzer` (сервіс) і клієнт працюють на одній машині (напр. локальна розробка/тест) —
`HA_ANALYZER_API_URL=http://127.0.0.1:8788` і той самий `.env`-токен, що й у сервіса.

## Підключення як MCP-сервер

`.mcp.json` / `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "ha-analyzer-config": {
      "command": "uv",
      "args": ["run", "--directory", "ha-analyzer-mcp", "ha-analyzer-mcp"],
      "env": {
        "HA_ANALYZER_API_URL": "http://<ip>:8788",
        "HA_ANALYZER_API_TOKEN": "<токен>"
      }
    }
  }
}
```

Ніякого SSH чи спільного файлу БД — звичайний локальний MCP-процес, що ходить у мережу.
Детальніше про підключення з віддаленого клієнта — [claude-client.md](../claude-client.md).

## Помилки

Якщо Control API повертає помилку (401 — невірний токен, 404 — не знайдено, 422 — невалідні
дані), `client.py` піднімає `ApiError` з деталями з відповіді сервера — модель побачить
зрозумілий текст помилки в результаті виклику tool, а не голий traceback.
