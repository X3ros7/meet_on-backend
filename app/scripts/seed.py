import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import create_engine, create_sessionmaker
from app.models import (
    CalendarEvent,
    Conference,
    ConferenceParticipant,
    ConferenceStatus,
    User,
    UserRole,
)
from app.security import hash_password


async def seed(session: AsyncSession, now: datetime | None = None) -> bool:
    count = (await session.execute(select(func.count()).select_from(User))).scalar_one()
    if count:
        return False

    now = now or datetime.now(UTC)
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def at(day_offset: int, hour: int, minute: int = 0) -> datetime:
        return today + timedelta(days=day_offset, hours=hour, minutes=minute)

    def make_user(
        name: str,
        email: str,
        password: str,
        created: datetime,
        *,
        role: UserRole = UserRole.user,
        bio: str = "",
        blocked: bool = False,
    ) -> User:
        return User(
            name=name,
            email=email,
            password_hash=hash_password(password),
            role=role,
            bio=bio,
            is_blocked=blocked,
            created_at=created,
        )

    admin = make_user(
        "Анастасія Столярова",
        "admin@meeton.app",
        "Admin123",
        datetime(2026, 1, 10, tzinfo=UTC),
        role=UserRole.admin,
        bio="Адміністратор системи MeetOn",
    )
    user = make_user(
        "Артем Сапко",
        "user@meeton.app",
        "User1234",
        datetime(2026, 2, 3, tzinfo=UTC),
        bio="Flutter-розробник",
    )
    vlad = make_user(
        "Владислав Рудаков", "vlad@meeton.app", "Vlad1234", datetime(2026, 2, 5, tzinfo=UTC)
    )
    olex = make_user(
        "Олександр Просвєтов", "olex@meeton.app", "Olex1234", datetime(2026, 2, 7, tzinfo=UTC)
    )
    blocked = make_user(
        "Заблокований Користувач",
        "blocked@meeton.app",
        "Block1234",
        datetime(2026, 3, 1, tzinfo=UTC),
        blocked=True,
    )
    session.add_all([admin, user, vlad, olex, blocked])
    await session.flush()

    standup = Conference(
        title="Daily Stand-up",
        description="Щоденна синхронізація команди",
        host_id=user.id,
        start_at=now - timedelta(minutes=10),
        status=ConferenceStatus.live,
    )
    planning = Conference(
        title="Sprint Planning",
        description="Планування спринту №2: декомпозиція беклогу",
        host_id=admin.id,
        start_at=at(1, 10),
        end_at=at(1, 11, 30),
        status=ConferenceStatus.scheduled,
        reminder_enabled=True,
    )
    demo = Conference(
        title="Демо для замовника",
        description="Демонстрація MVP: реєстрація, конференції, календар",
        host_id=user.id,
        start_at=at(3, 15),
        end_at=at(3, 16),
        status=ConferenceStatus.scheduled,
    )
    retro = Conference(
        title="Ретроспектива",
        description="Що пішло добре, що покращити",
        host_id=vlad.id,
        start_at=at(7, 17),
        end_at=at(7, 18),
        status=ConferenceStatus.scheduled,
        reminder_enabled=True,
    )
    session.add_all([standup, planning, demo, retro])
    await session.flush()

    session.add_all(
        [
            ConferenceParticipant(conference_id=standup.id, user_id=vlad.id),
            ConferenceParticipant(conference_id=standup.id, user_id=olex.id),
            CalendarEvent(
                owner_id=user.id,
                title="Здати лабораторну №2",
                description="Agile-методи розробки ПЗ",
                start_at=at(2, 9),
                end_at=at(2, 10),
            ),
            CalendarEvent(
                owner_id=user.id, title="Code review", start_at=at(0, 18), end_at=at(0, 19)
            ),
            CalendarEvent(
                owner_id=admin.id, title="Перевірка звітів", start_at=at(1, 14), end_at=at(1, 16)
            ),
        ]
    )
    await session.commit()
    return True


async def main() -> None:
    settings = get_settings()
    engine = create_engine(settings.database_url)
    try:
        async with create_sessionmaker(engine)() as session:
            created = await seed(session)
    finally:
        await engine.dispose()
    print("Demo data created" if created else "Database is not empty, seed skipped")


if __name__ == "__main__":
    asyncio.run(main())
