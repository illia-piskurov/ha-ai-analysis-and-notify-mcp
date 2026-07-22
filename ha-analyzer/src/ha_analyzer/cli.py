import sys


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "web"
    if cmd == "web":
        import uvicorn

        uvicorn.run("ha_analyzer.web.app:app", host="127.0.0.1", port=8787, reload=False)
    elif cmd == "init-db":
        from .db import init_db

        init_db()
        print("Схему БД створено (без демо-даних). Типи пристроїв/ролі/правила — через ha-analyzer-config MCP.")
    elif cmd == "seed":
        from .seed import seed

        seed()
    elif cmd == "worker":
        import asyncio

        from .analysis.scheduler import run_worker_forever

        asyncio.run(run_worker_forever())
    elif cmd == "mock-setup":
        from .scenarios import ensure_mock_device

        ensure_mock_device()
    elif cmd == "mock-scenario":
        from .scenarios import SCENARIOS, apply_scenario

        if len(sys.argv) < 3:
            print(f"Використання: mock-scenario <name>. Доступні: {', '.join(SCENARIOS)}")
            sys.exit(1)
        apply_scenario(sys.argv[2])
        print(f"Застосовано сценарій: {sys.argv[2]}")
    elif cmd == "mock-set":
        from . import mock_ha

        if len(sys.argv) < 4:
            print("Використання: mock-set <entity_id> <state> [unit]")
            sys.exit(1)
        entity_id, state = sys.argv[2], sys.argv[3]
        unit = sys.argv[4] if len(sys.argv) > 4 else None
        mock_ha.set_state(entity_id, state, unit_of_measurement=unit)
        print(f"{entity_id} = {state}")
    elif cmd == "analyze-once":
        import asyncio

        from .analysis.backend_factory import get_backend
        from .analysis.loop import analyze_device
        from .db import get_session
        from .models import Device

        if len(sys.argv) < 3:
            print("Використання: analyze-once <device_key>")
            sys.exit(1)
        device_key = sys.argv[2]

        async def _run() -> None:
            session = get_session()
            try:
                device = session.query(Device).filter_by(key=device_key).one()
                device_id, device_name = device.id, device.name
            finally:
                session.close()

            backend = get_backend()
            result = await analyze_device(device_id, device_name, backend)

            print("=== Виклики інструментів ===")
            for call in result.tool_calls:
                print(f"- {call['name']}({call['arguments']}) -> {call['result']}")
            print()
            print("=== Сповіщення (notify_anomaly) ===")
            if result.notifications:
                for n in result.notifications:
                    print(f"[{n['severity']}] {n['message']}")
            else:
                print("(модель не викликала notify_anomaly)")
            print()
            print("=== Фінальний висновок ===")
            print(result.verdict)

        asyncio.run(_run())
    elif cmd == "check-once":
        import asyncio

        from .analysis.rule_engine import check_device
        from .db import get_session
        from .models import Device

        if len(sys.argv) < 3:
            print("Використання: check-once <device_key>")
            sys.exit(1)
        device_key = sys.argv[2]

        async def _run() -> None:
            session = get_session()
            try:
                device = session.query(Device).filter_by(key=device_key).one()
                device_id, device_name = device.id, device.name
            finally:
                session.close()

            # dry_run=True — тільки перевірка правил (оновлює condition_since), без
            # виклику моделі навіть якщо правило вже спрацювало. Для дешевого дебагу.
            outcomes = await check_device(device_id, device_name, dry_run=True)
            if not outcomes:
                print("(для цього типу пристрою не налаштовано жодного trigger rule)")
                return
            for o in outcomes:
                status = "УМОВА ВИКОНАНА" if o.condition_met else "норма"
                extra = ""
                if o.condition_met:
                    extra = f" (sustained_ok={o.sustained_ok}, in_cooldown={o.in_cooldown})"
                print(f"- правило #{o.rule_id} [{o.role_key}] = {o.current_value} -> {status}{extra}")

        asyncio.run(_run())
    elif cmd == "trigger-once":
        import asyncio

        from .analysis.rule_engine import check_device
        from .db import get_session
        from .models import Device

        if len(sys.argv) < 3:
            print("Використання: trigger-once <device_key>")
            sys.exit(1)
        device_key = sys.argv[2]

        async def _run() -> None:
            session = get_session()
            try:
                device = session.query(Device).filter_by(key=device_key).one()
                device_id, device_name = device.id, device.name
            finally:
                session.close()

            # На відміну від check-once (dry_run=True), тут правило справді ескалує:
            # шаблон-шлях реально шле сповіщення й заводить Incident, LLM-шлях реально
            # викликає модель. Для тестового флоу "рушення інциденту -> resolve-incident".
            outcomes = await check_device(device_id, device_name, dry_run=False)
            for o in outcomes:
                print(f"- правило #{o.rule_id} [{o.role_key}] = {o.current_value} -> escalated={o.escalated}")

        asyncio.run(_run())
    elif cmd == "health":
        from .analysis.health import _stale_threshold_seconds, get_heartbeat_age_seconds

        for name in ("rule_engine", "scheduler"):
            age = get_heartbeat_age_seconds(name)
            if age is None:
                print(f"- {name}: ще жодного разу не запускався")
                continue
            threshold = _stale_threshold_seconds(name)
            status = "STALE" if age > threshold else "ok"
            print(f"- {name}: {age:.0f}с тому (поріг застарілості {threshold:.0f}с) -> {status}")
    elif cmd == "list-incidents":
        from .service import list_open_incidents

        incidents = list_open_incidents()
        if not incidents:
            print("(немає невирішених інцидентів)")
        for i in incidents:
            print(f"- #{i['id']} [{i['severity']}] {i['device_name']}: {i['message']} ({i['created_at']})")
    elif cmd == "resolve-incident":
        from .service import resolve_incident

        if len(sys.argv) < 4:
            print("Використання: resolve-incident <incident_id> <resolution_text>")
            sys.exit(1)
        incident_id = int(sys.argv[2])
        resolution_text = " ".join(sys.argv[3:])
        print(resolve_incident(incident_id, resolution_text))
    elif cmd == "search-incidents":
        from .service import find_similar_resolutions

        if len(sys.argv) < 3:
            print("Використання: search-incidents <query>")
            sys.exit(1)
        query = " ".join(sys.argv[2:])
        results = find_similar_resolutions(query)
        if not results:
            print("(нічого не знайдено — база вирішень порожня або запит занадто відмінний)")
        for r in results:
            print(f"- інцидент #{r['incident_id']} (distance={r['distance']:.3f}): {r['document']}")
    else:
        print(
            "Unknown command. Use one of: web, init-db, seed, worker, mock-setup, "
            "mock-scenario <name>, mock-set <entity_id> <state> [unit], analyze-once <device_key>, "
            "check-once <device_key>, trigger-once <device_key>, health, list-incidents, "
            "resolve-incident <id> <text>, search-incidents <query>."
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
