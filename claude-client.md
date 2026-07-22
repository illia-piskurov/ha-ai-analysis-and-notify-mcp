# Claude Desktop/Code ↔ `ha-analyzer` на віддаленому сервері

## Як це працює тепер

`ha-analyzer-config` MCP — це окремий легкий проєкт **`ha-analyzer-mcp/`**, який не має жодного
прямого доступу до БД. Він запускається **локально** на твоєму ПК (Claude Desktop/Code спавнить
його як звичайний stdio-підпроцес, як і будь-який MCP-сервер) і просто робить HTTP-запити до
**Control API**, який `ha-analyzer` (сервіс на Proxmox) віддає поряд з `worker`.

Тобто налаштування зводиться до **двох змінних середовища** — жодного SSH, жодного спільного
диска, жодної синхронізації файлів.

## 1. На сервері (Proxmox): переконайся, що Control API увімкнено

В `ha-analyzer/.env` на сервері:

```dotenv
HA_ANALYZER_API_TOKEN=<довгий випадковий секрет>
HA_ANALYZER_API_HOST=0.0.0.0
HA_ANALYZER_API_PORT=8788
```

`cli worker` (systemd-юніт `ha-analyzer-worker`, див. [deploy.md](deploy.md)) сам піднімає Control
API на цьому порту разом з rule engine/scheduler — окремого сервісу не потрібно.

Перевір ззовні контейнера/з іншої машини:

```bash
curl -H "Authorization: Bearer <токен>" http://<ip-proxmox>:8788/device-types
```

Має повернути `[]` (або список, якщо вже щось налаштовано) — без заголовка чи з невірним токеном
поверне `401`.

## 2. На своєму ПК: `ha-analyzer-mcp/.env`

Клонуй репо (або хоча б `ha-analyzer-mcp/`) на свою машину:

```dotenv
HA_ANALYZER_API_URL=http://<ip-proxmox>:8788
HA_ANALYZER_API_TOKEN=<той самий токен, що на сервері>
```

`uv sync` в `ha-analyzer-mcp/` — легкий install (лише `httpx` + `mcp[cli]`, без `sqlalchemy`/
`chromadb`/`fastembed`, які потрібні лише сервісу).

## 3. `claude_desktop_config.json` / `.mcp.json`

Windows: `%APPDATA%\Claude\claude_desktop_config.json`. Якщо там уже є інші MCP-сервери — додай
у наявний об'єкт `mcpServers`, не перезаписуй файл.

```json
{
  "mcpServers": {
    "ha-analyzer-config": {
      "command": "uv",
      "args": ["run", "--directory", "C:\\шлях\\до\\ha-analyzer-mcp", "ha-analyzer-mcp"],
      "env": {
        "HA_ANALYZER_API_URL": "http://<ip-proxmox>:8788",
        "HA_ANALYZER_API_TOKEN": "<токен>"
      }
    }
  }
}
```

(Env-змінні можна задати або тут у конфізі, або в `ha-analyzer-mcp/.env` — обидва варіанти
рівноцінні, `env` у конфізі зручніший, якщо тримаєш `.env` порожнім і не хочеш дублювати секрет
у двох місцях.)

Перезапусти Claude Desktop повністю (вийти з трею, не просто закрити вікно). У списку інструментів
мають з'явитись `ha-analyzer-config__*`.

`ha-data` MCP (доступ до самого HA) реєструється так само, як завжди — він взагалі не залежить від
`ha-analyzer` і ходить прямо в HA REST API, тому його налаштування ця зміна не торкається.

## 4. Чого очікувати

- Кожен виклик tool — окремий короткий HTTP-запит (з мережевою затримкою, не постійне з'єднання)
  — набагато стійкіше за попередній SSH-тунель: розрив мережі ламає тільки той один виклик, а не
  всю сесію MCP-сервера.
- Кілька людей/клієнтів можуть підключатись одночасно — Control API це звичайний stateless HTTP,
  без файлових блокувань, які були б проблемою при спільному мережевому доступі до SQLite.
- `worker` (сам моніторинг) працює на сервері незалежно від того, чи відкрита розмова з Claude —
  MCP/Control API лише конфігурують ту саму базу, яку воркер читає постійно.

## 5. Безпека мережі

Bearer-токен по plain HTTP всередині недовіреної мережі — сніфабельний. Якщо `ha-analyzer` і
клієнт спілкуються не в межах довіреного LAN:

- **Рекомендовано:** підніми [Tailscale](https://tailscale.com/) (або WireGuard) між сервером і
  своїм ПК — увесь трафік до Control API йде через зашифрований mesh-тунель, `HA_ANALYZER_API_URL`
  вказує на Tailscale-адресу контейнера, і зовнішній світ порт 8788 взагалі не бачить.
- **Альтернатива:** reverse-proxy (nginx/Caddy) з TLS перед Control API, якщо потрібен доступ
  через звичайний інтернет без VPN.

Без жодного з цих кроків тримай `ha-analyzer` доступним лише у своїй локальній мережі (firewall
на рівні Proxmox/роутера) — не відкривай порт 8788 назовні без шифрування.
