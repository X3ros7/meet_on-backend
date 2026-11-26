from httpx import AsyncClient
from sqlalchemy import func, select

from app.models import CalendarEvent, Conference, User
from app.scripts.seed import seed


async def test_seed_creates_mock_dataset(client: AsyncClient, sessionmaker):
    async with sessionmaker() as session:
        assert await seed(session) is True
        assert (await session.execute(select(func.count()).select_from(User))).scalar_one() == 5
        assert (
            await session.execute(select(func.count()).select_from(Conference))
        ).scalar_one() == 4
        assert (
            await session.execute(select(func.count()).select_from(CalendarEvent))
        ).scalar_one() == 3

    admin = await client.post(
        "/auth/login", json={"email": "admin@meeton.app", "password": "Admin123"}
    )
    assert admin.status_code == 200
    assert admin.json()["user"]["role"] == "admin"

    user = await client.post(
        "/auth/login", json={"email": "user@meeton.app", "password": "User1234"}
    )
    headers = {"Authorization": f"Bearer {user.json()['token']}"}
    conferences = (await client.get("/conferences", headers=headers)).json()
    assert [c["title"] for c in conferences][0] == "Daily Stand-up"
    assert conferences[0]["status"] == "live"
    assert len(conferences[0]["participantIds"]) == 2
    events = (await client.get("/events", headers=headers)).json()
    assert len(events) == 2

    blocked = await client.post(
        "/auth/login", json={"email": "blocked@meeton.app", "password": "Block1234"}
    )
    assert blocked.status_code == 403


async def test_seed_is_skipped_when_database_is_not_empty(sessionmaker):
    async with sessionmaker() as session:
        assert await seed(session) is True
    async with sessionmaker() as session:
        assert await seed(session) is False
        assert (await session.execute(select(func.count()).select_from(User))).scalar_one() == 5
