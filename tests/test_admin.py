from httpx import AsyncClient

from tests.conftest import PASSWORD


async def test_admin_endpoints_require_admin_role(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    assert (await client.get("/admin/users", headers=headers)).status_code == 403
    assert (await client.post("/admin/users", json={}, headers=headers)).status_code == 403
    assert (await client.get("/admin/users")).status_code == 401


async def test_list_users(client: AsyncClient, alice, admin, auth_headers):
    response = await client.get("/admin/users", headers=await auth_headers(admin.email))
    assert response.status_code == 200
    emails = {u["email"] for u in response.json()}
    assert emails == {alice.email, admin.email}


async def test_create_user_with_role(client: AsyncClient, admin, auth_headers):
    headers = await auth_headers(admin.email)
    response = await client.post(
        "/admin/users",
        json={
            "name": "Second Admin",
            "email": "admin2@example.com",
            "password": PASSWORD,
            "role": "admin",
        },
        headers=headers,
    )
    assert response.status_code == 201
    assert response.json()["role"] == "admin"
    login = await client.post(
        "/auth/login", json={"email": "admin2@example.com", "password": PASSWORD}
    )
    assert login.status_code == 200


async def test_create_user_defaults_to_user_role(client: AsyncClient, admin, auth_headers):
    response = await client.post(
        "/admin/users",
        json={"name": "Plain User", "email": "plain@example.com", "password": PASSWORD},
        headers=await auth_headers(admin.email),
    )
    assert response.status_code == 201
    assert response.json()["role"] == "user"


async def test_create_user_duplicate_email(client: AsyncClient, alice, admin, auth_headers):
    response = await client.post(
        "/admin/users",
        json={"name": "Dup User", "email": alice.email, "password": PASSWORD},
        headers=await auth_headers(admin.email),
    )
    assert response.status_code == 409
    assert response.json()["code"] == "emailTaken"


async def test_block_and_unblock_user(client: AsyncClient, alice, admin, auth_headers):
    headers = await auth_headers(admin.email)
    blocked = await client.patch(
        f"/admin/users/{alice.id}", json={"isBlocked": True}, headers=headers
    )
    assert blocked.json()["isBlocked"] is True
    login = await client.post("/auth/login", json={"email": alice.email, "password": PASSWORD})
    assert login.status_code == 403
    unblocked = await client.patch(
        f"/admin/users/{alice.id}", json={"isBlocked": False}, headers=headers
    )
    assert unblocked.json()["isBlocked"] is False
    login = await client.post("/auth/login", json={"email": alice.email, "password": PASSWORD})
    assert login.status_code == 200


async def test_change_role(client: AsyncClient, alice, admin, auth_headers):
    response = await client.patch(
        f"/admin/users/{alice.id}",
        json={"role": "admin"},
        headers=await auth_headers(admin.email),
    )
    assert response.status_code == 200
    assert response.json()["role"] == "admin"


async def test_update_unknown_user(client: AsyncClient, admin, auth_headers):
    response = await client.patch(
        "/admin/users/00000000-0000-0000-0000-000000000000",
        json={"isBlocked": True},
        headers=await auth_headers(admin.email),
    )
    assert response.status_code == 404
    assert response.json()["code"] == "userNotFound"


async def test_admin_cannot_block_demote_or_delete_self(client: AsyncClient, admin, auth_headers):
    headers = await auth_headers(admin.email)
    block = await client.patch(
        f"/admin/users/{admin.id}", json={"isBlocked": True}, headers=headers
    )
    demote = await client.patch(f"/admin/users/{admin.id}", json={"role": "user"}, headers=headers)
    delete = await client.delete(f"/admin/users/{admin.id}", headers=headers)
    for response in (block, demote, delete):
        assert response.status_code == 409
        assert response.json()["code"] == "cannotModifySelf"


async def test_delete_user(client: AsyncClient, alice, admin, auth_headers):
    headers = await auth_headers(admin.email)
    assert (await client.delete(f"/admin/users/{alice.id}", headers=headers)).status_code == 204
    users = (await client.get("/admin/users", headers=headers)).json()
    assert [u["email"] for u in users] == [admin.email]
    missing = await client.delete(f"/admin/users/{alice.id}", headers=headers)
    assert missing.status_code == 404
