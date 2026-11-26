import pytest
from httpx import AsyncClient

from tests.conftest import PASSWORD


async def test_register_returns_tokens_and_camel_case_user(client: AsyncClient):
    response = await client.post(
        "/auth/register",
        json={"name": "  New User ", "email": "New@Example.com", "password": PASSWORD},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["token"] and body["refreshToken"]
    assert body["user"]["name"] == "New User"
    assert body["user"]["email"] == "New@Example.com"
    assert body["user"]["role"] == "user"
    assert body["user"]["isBlocked"] is False
    assert body["user"]["bio"] == ""
    assert body["user"]["createdAt"].endswith("Z")


async def test_register_duplicate_email_is_case_insensitive(client: AsyncClient, alice):
    response = await client.post(
        "/auth/register",
        json={"name": "Other", "email": "ALICE@example.com", "password": PASSWORD},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "emailTaken"
    assert response.json()["message"]


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"name": "A", "email": "a@example.com", "password": PASSWORD}, "name"),
        ({"name": "Anna", "email": "not-an-email", "password": PASSWORD}, "email"),
        ({"name": "Anna", "email": "a@example.com", "password": "short1"}, "password"),
        ({"name": "Anna", "email": "a@example.com", "password": "onlyletters"}, "password"),
        ({"name": "Anna", "email": "a@example.com", "password": "12345678"}, "password"),
    ],
)
async def test_register_validation(client: AsyncClient, payload: dict, field: str):
    response = await client.post("/auth/register", json=payload)
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation"
    assert body["errors"][0]["field"] == field


async def test_login_success(client: AsyncClient, alice):
    response = await client.post(
        "/auth/login", json={"email": "Alice@Example.com", "password": PASSWORD}
    )
    assert response.status_code == 200
    assert response.json()["user"]["id"] == str(alice.id)


async def test_login_wrong_password(client: AsyncClient, alice):
    response = await client.post(
        "/auth/login", json={"email": alice.email, "password": "WrongPass1"}
    )
    assert response.status_code == 401
    assert response.json()["code"] == "invalidCredentials"


async def test_login_unknown_user(client: AsyncClient):
    response = await client.post(
        "/auth/login", json={"email": "ghost@example.com", "password": PASSWORD}
    )
    assert response.status_code == 401
    assert response.json()["code"] == "invalidCredentials"


async def test_login_blocked_account(client: AsyncClient, create_user):
    await create_user("blocked@example.com", blocked=True)
    response = await client.post(
        "/auth/login", json={"email": "blocked@example.com", "password": PASSWORD}
    )
    assert response.status_code == 403
    assert response.json()["code"] == "accountBlocked"


async def test_login_rate_limit_after_repeated_failures(client: AsyncClient, alice):
    for _ in range(3):
        response = await client.post(
            "/auth/login", json={"email": alice.email, "password": "WrongPass1"}
        )
        assert response.status_code == 401
    response = await client.post("/auth/login", json={"email": alice.email, "password": PASSWORD})
    assert response.status_code == 429
    assert response.json()["code"] == "tooManyAttempts"


async def test_successful_login_resets_failure_counter(client: AsyncClient, alice):
    for _ in range(2):
        await client.post("/auth/login", json={"email": alice.email, "password": "WrongPass1"})
    ok = await client.post("/auth/login", json={"email": alice.email, "password": PASSWORD})
    assert ok.status_code == 200
    for _ in range(2):
        response = await client.post(
            "/auth/login", json={"email": alice.email, "password": "WrongPass1"}
        )
        assert response.status_code == 401


async def test_protected_endpoint_requires_token(client: AsyncClient):
    response = await client.get("/users/me")
    assert response.status_code == 401
    assert response.json()["code"] == "notAuthenticated"


async def test_garbage_token_is_rejected(client: AsyncClient):
    response = await client.get("/users/me", headers={"Authorization": "Bearer nope"})
    assert response.status_code == 401


async def test_refresh_token_cannot_be_used_as_access_token(client: AsyncClient, alice):
    login = (
        await client.post("/auth/login", json={"email": alice.email, "password": PASSWORD})
    ).json()
    response = await client.get(
        "/users/me", headers={"Authorization": f"Bearer {login['refreshToken']}"}
    )
    assert response.status_code == 401


async def test_logout_revokes_session(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    assert (await client.get("/users/me", headers=headers)).status_code == 200
    assert (await client.post("/auth/logout", headers=headers)).status_code == 204
    assert (await client.get("/users/me", headers=headers)).status_code == 401


async def test_logout_requires_auth(client: AsyncClient):
    assert (await client.post("/auth/logout")).status_code == 401


async def test_refresh_rotates_tokens(client: AsyncClient, alice):
    login = (
        await client.post("/auth/login", json={"email": alice.email, "password": PASSWORD})
    ).json()
    response = await client.post("/auth/refresh", json={"refreshToken": login["refreshToken"]})
    assert response.status_code == 200
    pair = response.json()
    assert pair["refreshToken"] != login["refreshToken"]
    me = await client.get("/users/me", headers={"Authorization": f"Bearer {pair['token']}"})
    assert me.status_code == 200


async def test_refresh_token_reuse_revokes_session(client: AsyncClient, alice):
    login = (
        await client.post("/auth/login", json={"email": alice.email, "password": PASSWORD})
    ).json()
    first = (
        await client.post("/auth/refresh", json={"refreshToken": login["refreshToken"]})
    ).json()
    replay = await client.post("/auth/refresh", json={"refreshToken": login["refreshToken"]})
    assert replay.status_code == 401
    after = await client.post("/auth/refresh", json={"refreshToken": first["refreshToken"]})
    assert after.status_code == 401
    me = await client.get("/users/me", headers={"Authorization": f"Bearer {first['token']}"})
    assert me.status_code == 401


async def test_refresh_rejects_access_token(client: AsyncClient, alice):
    login = (
        await client.post("/auth/login", json={"email": alice.email, "password": PASSWORD})
    ).json()
    response = await client.post("/auth/refresh", json={"refreshToken": login["token"]})
    assert response.status_code == 401


async def test_blocked_user_with_live_token_is_rejected(
    client: AsyncClient, alice, admin, auth_headers
):
    alice_headers = await auth_headers(alice.email)
    admin_headers = await auth_headers(admin.email)
    blocked = await client.patch(
        f"/admin/users/{alice.id}", json={"isBlocked": True}, headers=admin_headers
    )
    assert blocked.status_code == 200
    response = await client.get("/users/me", headers=alice_headers)
    assert response.status_code == 403
    assert response.json()["code"] == "accountBlocked"
