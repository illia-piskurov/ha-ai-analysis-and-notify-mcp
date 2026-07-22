# Деплой на Proxmox

## Контейнер чи віртуалка?

**Контейнера (LXC) достатньо.** Система — це звичайний Python-процес (без GPU, без спеціальних ядерних модулів, без Docker-в-Docker), embeddings (`fastembed`) рахуються на CPU через ONNX runtime. Unprivileged LXC з Debian/Ubuntu — легший і швидший за VM, для цього кейсу немає причин платити оверхед віртуалізації.

Рекомендовані параметри LXC:
- Шаблон: Debian 12 або Ubuntu 22.04/24.04.
- 2 vCPU, 2 ГБ RAM (embedding-модель ~220МБ у пам'яті + Python — з запасом вистачить; менше 1 ГБ не пробував, ризиковано).
- 8-10 ГБ диску (репо + `.venv` для двох проєктів + SQLite + chromadb — з запасом).
- Мережевий доступ: до Home Assistant (`HA_URL`), і назовні в інтернет (одноразово — HuggingFace Hub для embedding-моделі; постійно — якщо `MODEL_BACKEND=anthropic` або `openai_compatible` вказує на зовнішній ендпоінт).

## 1. Базові пакети в контейнері

```bash
apt update && apt install -y git curl python3
curl -LsSf https://astral.sh/uv/install.sh | sh
source $HOME/.local/bin/env   # або перезайти в сесію
```

## 2. Клонування репо

```bash
cd /opt
git clone <your-repo-url> ha-mcp
cd ha-mcp
```

## 3. Встановлення залежностей (обидва проєкти незалежні)

```bash
cd ha-data-mcp && uv sync && cd ..
cd ha-analyzer && uv sync && cd ..
```

## 4. Конфігурація `.env`

### `ha-data-mcp/.env`

```dotenv
HA_URL=http://<адреса HA>:8123
HA_TOKEN=<long-lived access token з HA>
```

### `ha-analyzer/.env`

Скопіюй `.env.example` і заповни під прод (реальний HA, реальна модель):

```bash
cd ha-analyzer
cp .env.example .env
```

Ключове, що треба виставити:

```dotenv
MOCK_HA=false
HA_URL=http://<адреса HA>:8123
HA_TOKEN=<той самий або окремий токен>

MODEL_BACKEND=anthropic          # або openai_compatible, якщо є свій LLM-ендпоінт
ANTHROPIC_API_KEY=<ключ>
ANTHROPIC_MODEL=claude-sonnet-5

ANALYSIS_INTERVAL_MINUTES=60
RULE_CHECK_INTERVAL_SECONDS=60

# Control API для тонкого MCP-клієнта (ha-analyzer-mcp/, запускається на машині користувача) —
# токен ОБОВ'ЯЗКОВИЙ, згенеруй довгий випадковий секрет (напр. `openssl rand -hex 32`)
HA_ANALYZER_API_TOKEN=<довгий випадковий секрет>
HA_ANALYZER_API_HOST=0.0.0.0
HA_ANALYZER_API_PORT=8788

# опційно, якщо є Notify Guard / Telegram-бот
NOTIFY_GUARD_ENABLED=true
NOTIFY_GUARD_URL=http://<адреса Node-RED>:8000
```

`CHROMA_DB_PATH`/`EMBEDDING_MODEL_NAME`/`HA_ANALYZER_DB` можна лишити дефолтними — усе відносно `ha-analyzer/data/`.

Проєкт `ha-analyzer-mcp/` (MCP-клієнт) на сервері **не потрібен взагалі** — він призначений для машини користувача (див. [claude-client.md](claude-client.md)), не встановлюй/не запускай його тут.

## 5. Ініціалізація БД

```bash
cd ha-analyzer
uv run python -m ha_analyzer.cli init-db
```

Тільки створює схему (таблиці) — жодних демо-даних. Типи пристроїв/ролі/trigger rules для реального
обладнання додавай потім розмовою через `ha-analyzer-config` MCP (`ha-analyzer-mcp/`), не через seed.

**НЕ використовуй `cli seed` на проді** — це демо-фікстура (типи "generator"/"compressor" з
прикладними порогами й trigger rules, розрахована на `cli mock-setup`/мок-сценарії для локальної
розробки). Якщо запустиш її на проді, отримаєш ці демо-правила у своїй реальній базі. Ідемпотентно
в обидва боки — `init-db` можна запускати повторно (просто пересвідчиться, що таблиці є).

## 6. Прогріти embedding-модель (опційно, але рекомендовано)

Перший реальний виклик RAG (коли хтось викличе `resolve_incident`) сам завантажить модель embeddings з HuggingFace Hub (~220МБ). Якщо хочеш зробити це заздалегідь (щоб перший реальний виклик не чекав на завантаження):

```bash
uv run python -c "from ha_analyzer.analysis.rag import _get_embedder; _get_embedder()"
```

Якщо контейнер без прямого доступу в інтернет — прогрій модель на машині з доступом і скопіюй кеш HuggingFace (`~/.cache/huggingface`) в контейнер.

## 7. Перевірка перед проду

```bash
uv run pytest   # має пройти без live HA/мережі
```

Опційно — прогнати мок-сценарії (`MOCK_HA=true`), щоб переконатись, що вся логіка (rule engine, шаблони, RAG) працює саме на цій машині, перш ніж вмикати `MOCK_HA=false`.

## 8. Systemd-юніти (постійна робота)

### Воркер (обов'язковий — це і є "система, що моніторить")

`/etc/systemd/system/ha-analyzer-worker.service`:

```ini
[Unit]
Description=ha-analyzer worker (rule engine + scheduler)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/ha-mcp/ha-analyzer
ExecStart=/root/.local/bin/uv run python -m ha_analyzer.cli worker
Restart=on-failure
RestartSec=10
User=root

[Install]
WantedBy=multi-user.target
```

### Read-only вебка (опційно — для перегляду стану бази з браузера)

`/etc/systemd/system/ha-analyzer-web.service`:

```ini
[Unit]
Description=ha-analyzer read-only web viewer
After=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/ha-mcp/ha-analyzer
ExecStart=/root/.local/bin/uv run python -m uvicorn ha_analyzer.web.app:app --host 0.0.0.0 --port 8787
Restart=on-failure
RestartSec=10
User=root

[Install]
WantedBy=multi-user.target
```

Вебка слухає `127.0.0.1:8787` — якщо треба доступ ззовні контейнера, постав reverse proxy (nginx/Caddy) з базовою автентифікацією; сам сервіс не має логіну (памʼятай — це лише перегляд, без форм запису, але текст усе одно може бути чутливий).

Активація:

```bash
systemctl daemon-reload
systemctl enable --now ha-analyzer-worker
systemctl enable --now ha-analyzer-web   # якщо треба вебку
systemctl status ha-analyzer-worker
journalctl -u ha-analyzer-worker -f
```

## 9. MCP — де що запускати

- **`ha-analyzer-config`** (проєкт `ha-analyzer-mcp/`) — запускається **на машині користувача**, не на сервері. Він не має прямого доступу до БД — лише ходить у Control API (крок 4/8, порт `HA_ANALYZER_API_PORT`) по мережі. Налаштування з боку клієнта — [claude-client.md](claude-client.md).
- **`ha-data`** (проєкт `ha-data-mcp/`) — теж локально на машині користувача, і теж не залежить від `ha-analyzer` — ходить прямо в HA REST API (`HA_URL`/`HA_TOKEN` у його власному `.env`).

Тобто на сервері з MCP нічого запускати не треба — тільки `worker` (крок 8), який сам віддає Control API.

Переконайся, що порт `HA_ANALYZER_API_PORT` (8788) досяжний з машини користувача (firewall/VPN), і не відкривай його в публічний інтернет без TLS/VPN — токен по plain HTTP сніфабельний у недовіреній мережі (детальніше — розділ "Безпека мережі" в [claude-client.md](claude-client.md)).

## 10. Бекап

Найважливіші дані — не код, а:

```
ha-analyzer/data/ha_analyzer.db   # типи пристроїв, ролі, trigger rules, knowledge notes, інциденти
ha-analyzer/data/chroma/          # RAG-база вирішень
```

Періодичний `cp`/`rsync` цих двох шляхів кудись поза контейнером — досить (SQLite-файл і chromadb-директорія самодостатні, спеціального dump-формату не треба).

## 11. Оновлення системи

```bash
cd /opt/ha-mcp
git pull
cd ha-data-mcp && uv sync && cd ..
cd ha-analyzer && uv sync && cd ..
systemctl restart ha-analyzer-worker
systemctl restart ha-analyzer-web   # якщо запущена
```

Схема БД (`Base.metadata.create_all`) підхоплює нові таблиці автоматично при старті — окремих міграцій поки не потрібно (додавання таблиць, не зміна існуючих).


## Сброс базы

Проверил: init-db действительно не вызывает seed() и делает только Base.metadata.create_all(engine) — то есть
создаёт таблицы, но не добавляет ни generator/compressor, ни mock-устройства.

Причина в другом: файл базы уже лежит в репозитории и отслеживается Git:
Это несоответствие deploy.md: продовая БД не должна быть закоммичена в репозиторий. Пока не удаляйте ничего, если
уже успели добавить реальные данные.

Если в этой БД только демо и вы хотите начать чисто, сделайте обратимый бэкап и создайте новую:

cd /opt/ha-mcp/ha-analyzer
systemctl stop ha-analyzer-worker ha-analyzer-web

mv data/ha_analyzer.db data/ha_analyzer.db.demo-backup
uv run python -m ha_analyzer.cli init-db

systemctl start ha-analyzer-worker ha-analyzer-web

Старый файл останется как data/ha_analyzer.db.demo-backup, его не удаляем. Затем в вебке не должно быть demo
generator/compressor.

 ~/ha-ai-analysis-and-notify-mcp/ha-analyzer сейчас тут лежит. Как переместить правильно?


• Остановите сервисы, переместите весь репозиторий в ожидаемый инструкцией путь и запустите снова:

  systemctl stop ha-analyzer-worker ha-analyzer-web

  cd /opt/ha-mcp/ha-analyzer
  /root/.local/bin/uv sync

  systemctl daemon-reload
  systemctl start ha-analyzer-worker
  systemctl start ha-analyzer-web
  systemctl status ha-analyzer-worker

  Проверка пути:

  ls -la /opt/ha-mcp/ha-analyzer

  После этого WorkingDirectory=/opt/ha-mcp/ha-analyzer в обоих unit-файлах уже будет правильным, менять их не
  нужно.
  ничего не вывела — проверка пройдена и перенос выполнен.