from datetime import UTC, datetime, timedelta

from httpx import AsyncClient

from tests.conftest import PASSWORD


async def test_get_me(client: AsyncClient, alice, auth_headers):
    response = await client.get("/users/me", headers=await auth_headers(alice.email))
    assert response.status_code == 200
    assert response.json()["email"] == alice.email


async def test_update_profile(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    response = await client.patch(
        "/users/me",
        json={"name": "Alice Cooper", "email": "alice.new@example.com", "bio": " Hello "},
        headers=headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Alice Cooper"
    assert body["email"] == "alice.new@example.com"
    assert body["bio"] == "Hello"
    relogin = await client.post(
        "/auth/login", json={"email": "alice.new@example.com", "password": PASSWORD}
    )
    assert relogin.status_code == 200


async def test_update_profile_keeps_own_email(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    response = await client.patch(
        "/users/me",
        json={"name": "Alice Two", "email": alice.email, "bio": ""},
        headers=headers,
    )
    assert response.status_code == 200


async def test_update_profile_email_in_use(client: AsyncClient, alice, bob, auth_headers):
    headers = await auth_headers(alice.email)
    response = await client.patch(
        "/users/me",
        json={"name": "Alice", "email": bob.email.upper(), "bio": ""},
        headers=headers,
    )
    assert response.status_code == 409
    assert response.json()["code"] == "emailInUse"


async def test_delete_account_cascades_and_revokes_session(
    client: AsyncClient, alice, bob, auth_headers
):
    alice_headers = await auth_headers(alice.email)
    bob_headers = await auth_headers(bob.email)
    start = datetime.now(UTC) + timedelta(days=1)
    await client.post(
        "/events",
        json={
            "title": "Mine",
            "start": start.isoformat(),
            "end": (start + timedelta(hours=1)).isoformat(),
        },
        headers=alice_headers,
    )
    conference = (
        await client.post("/conferences", json={"title": "Alice call"}, headers=alice_headers)
    ).json()
    await client.post(f"/conferences/{conference['id']}/join", headers=bob_headers)

    assert (await client.delete("/users/me", headers=alice_headers)).status_code == 204
    assert (await client.get("/users/me", headers=alice_headers)).status_code == 401

    conferences = (await client.get("/conferences", headers=bob_headers)).json()
    assert conferences == []
    login = await client.post("/auth/login", json={"email": alice.email, "password": PASSWORD})
    assert login.status_code == 401
