from typing import Any

import httpx

from . import config


class ApiError(Exception):
    pass


def _headers() -> dict[str, str]:
    if not config.API_URL:
        raise ApiError("HA_ANALYZER_API_URL не задано — вкажи адресу Control API в .env.")
    if not config.API_TOKEN:
        raise ApiError("HA_ANALYZER_API_TOKEN не задано — вкажи токен Control API в .env.")
    return {"Authorization": f"Bearer {config.API_TOKEN}"}


async def _request(method: str, path: str, *, json: dict[str, Any] | None = None, params: dict[str, Any] | None = None) -> Any:
    async with httpx.AsyncClient(base_url=config.API_URL, headers=_headers(), timeout=30.0) as client:
        resp = await client.request(method, path, json=json, params=params)
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except Exception:
                detail = resp.text
            raise ApiError(f"Control API {resp.status_code}: {detail}")
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()


async def get(path: str, params: dict[str, Any] | None = None) -> Any:
    return await _request("GET", path, params=params)


async def post(path: str, json: dict[str, Any]) -> Any:
    return await _request("POST", path, json=json)


async def delete(path: str) -> Any:
    return await _request("DELETE", path)
