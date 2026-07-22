import httpx
import pytest

from ha_analyzer_mcp import client, config


@pytest.fixture(autouse=True)
def _configured(monkeypatch):
    monkeypatch.setattr(config, "API_URL", "http://test-server:8788")
    monkeypatch.setattr(config, "API_TOKEN", "secret-token")


def _install_transport(monkeypatch, handler):
    transport = httpx.MockTransport(handler)

    class FakeAsyncClient(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)


@pytest.mark.asyncio
async def test_get_sends_bearer_token_and_returns_json(monkeypatch):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json=[{"key": "generator"}])

    _install_transport(monkeypatch, handler)

    result = await client.get("/device-types")

    assert result == [{"key": "generator"}]
    assert captured["auth"] == "Bearer secret-token"
    assert captured["url"] == "http://test-server:8788/device-types"


@pytest.mark.asyncio
async def test_get_with_params(monkeypatch):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["query"] = str(request.url.params)
        return httpx.Response(200, json=[])

    _install_transport(monkeypatch, handler)

    await client.get("/entities/search", {"q": "gen1"})

    assert "q=gen1" in captured["query"]


@pytest.mark.asyncio
async def test_post_sends_json_body(monkeypatch):
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = request.content
        return httpx.Response(200, json={"id": 1})

    _install_transport(monkeypatch, handler)

    result = await client.post("/device-types", {"key": "generator", "name": "Генератор"})

    assert result == {"id": 1}
    assert b"generator" in captured["body"]


@pytest.mark.asyncio
async def test_error_response_raises_api_error_with_detail(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "Відсутній або невірний Authorization"})

    _install_transport(monkeypatch, handler)

    with pytest.raises(client.ApiError, match="Відсутній або невірний Authorization"):
        await client.get("/device-types")


@pytest.mark.asyncio
async def test_delete_returns_none_on_empty_response(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "deleted"})

    _install_transport(monkeypatch, handler)

    result = await client.delete("/roles/1")
    assert result == {"status": "deleted"}


def test_missing_url_raises_before_request(monkeypatch):
    monkeypatch.setattr(config, "API_URL", "")
    with pytest.raises(client.ApiError, match="HA_ANALYZER_API_URL"):
        client._headers()


def test_missing_token_raises_before_request(monkeypatch):
    monkeypatch.setattr(config, "API_TOKEN", "")
    with pytest.raises(client.ApiError, match="HA_ANALYZER_API_TOKEN"):
        client._headers()
