from .db import get_session
from .models import AppSetting


def get_setting(key: str, default: str | None = None) -> str | None:
    session = get_session()
    try:
        row = session.get(AppSetting, key)
        return row.value if row else default
    finally:
        session.close()


def set_setting(key: str, value: str) -> None:
    session = get_session()
    try:
        row = session.get(AppSetting, key)
        if row is None:
            row = AppSetting(key=key, value=value)
            session.add(row)
        else:
            row.value = value
        session.commit()
    finally:
        session.close()
