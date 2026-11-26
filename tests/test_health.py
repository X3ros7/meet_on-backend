from httpx import AsyncClient


async def test_health(client: AsyncClient):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok", "redis": "ok"}


async def test_unknown_route_uses_error_format(client: AsyncClient):
    response = await client.get("/nope")
    assert response.status_code == 404
    assert response.json()["code"] == "notFound"
