import pytest
from httpx import AsyncClient

URL = "/users/me/notification-settings"


async def test_defaults(client: AsyncClient, alice, auth_headers):
    response = await client.get(URL, headers=await auth_headers(alice.email))
    assert response.status_code == 200
    assert response.json() == {
        "phone": None,
        "notifyEmail": True,
        "notifySms": False,
        "reminderMinutes": 30,
        "locale": "uk",
        "timezone": "UTC",
    }


async def test_requires_auth(client: AsyncClient):
    assert (await client.get(URL)).status_code == 401
    assert (await client.patch(URL, json={})).status_code == 401


async def test_update_all_fields_and_normalize_phone(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    response = await client.patch(
        URL,
        json={
            "phone": "+380 (67) 123-45-67",
            "notifySms": True,
            "notifyEmail": False,
            "reminderMinutes": 60,
            "locale": "en",
            "timezone": "Europe/Kyiv",
        },
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json() == {
        "phone": "+380671234567",
        "notifyEmail": False,
        "notifySms": True,
        "reminderMinutes": 60,
        "locale": "en",
        "timezone": "Europe/Kyiv",
    }
    again = await client.get(URL, headers=headers)
    assert again.json() == response.json()


async def test_partial_update_keeps_other_fields(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    await client.patch(URL, json={"phone": "+380671234567", "notifySms": True}, headers=headers)
    response = await client.patch(URL, json={"reminderMinutes": 5}, headers=headers)
    body = response.json()
    assert body["reminderMinutes"] == 5
    assert body["phone"] == "+380671234567"
    assert body["notifySms"] is True


async def test_sms_requires_phone(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    response = await client.patch(URL, json={"notifySms": True}, headers=headers)
    assert response.status_code == 422
    assert response.json()["code"] == "phoneRequired"
    unchanged = await client.get(URL, headers=headers)
    assert unchanged.json()["notifySms"] is False


async def test_clearing_phone_disables_sms(client: AsyncClient, alice, auth_headers):
    headers = await auth_headers(alice.email)
    await client.patch(URL, json={"phone": "+380671234567", "notifySms": True}, headers=headers)
    response = await client.patch(URL, json={"phone": None}, headers=headers)
    assert response.status_code == 200
    assert response.json()["phone"] is None
    assert response.json()["notifySms"] is False


async def test_clearing_phone_while_keeping_sms_is_rejected(
    client: AsyncClient, alice, auth_headers
):
    headers = await auth_headers(alice.email)
    await client.patch(URL, json={"phone": "+380671234567", "notifySms": True}, headers=headers)
    response = await client.patch(URL, json={"phone": None, "notifySms": True}, headers=headers)
    assert response.status_code == 422
    assert response.json()["code"] == "phoneRequired"


@pytest.mark.parametrize(
    ("payload", "field"),
    [
        ({"phone": "0671234567"}, "phone"),
        ({"phone": "+12"}, "phone"),
        ({"phone": "+380abc"}, "phone"),
        ({"reminderMinutes": 0}, "reminderMinutes"),
        ({"reminderMinutes": 10081}, "reminderMinutes"),
        ({"locale": "de"}, "locale"),
        ({"timezone": "Mars/Phobos"}, "timezone"),
    ],
)
async def test_validation(client: AsyncClient, alice, auth_headers, payload, field):
    response = await client.patch(URL, json=payload, headers=await auth_headers(alice.email))
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation"
    assert body["errors"][0]["field"] == field
