import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import (
    cannot_modify_self,
    email_in_use,
    email_taken,
    user_not_found,
)
from app.models import User, UserRole
from app.schemas.user import AdminUserUpdate, ProfileUpdate
from app.security import hash_password


async def get_by_id(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.get(User, user_id)


async def get_by_email(session: AsyncSession, email: str) -> User | None:
    stmt = select(User).where(func.lower(User.email) == email.strip().lower())
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_users(session: AsyncSession) -> list[User]:
    result = await session.execute(select(User).order_by(User.created_at, User.name))
    return list(result.scalars())


async def create_user(
    session: AsyncSession,
    *,
    name: str,
    email: str,
    password: str,
    role: UserRole = UserRole.user,
) -> User:
    if await get_by_email(session, email) is not None:
        raise email_taken()
    user = User(
        name=name,
        email=email,
        password_hash=hash_password(password),
        role=role,
        is_blocked=False,
        bio="",
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise email_taken() from None
    return user


async def update_profile(session: AsyncSession, user: User, data: ProfileUpdate) -> User:
    other = await get_by_email(session, data.email)
    if other is not None and other.id != user.id:
        raise email_in_use()
    user.name = data.name
    user.email = data.email
    user.bio = data.bio
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise email_in_use() from None
    return user


async def delete_user(session: AsyncSession, user: User) -> None:
    await session.delete(user)
    await session.commit()


async def admin_update_user(
    session: AsyncSession, actor: User, user_id: uuid.UUID, data: AdminUserUpdate
) -> User:
    user = await get_by_id(session, user_id)
    if user is None:
        raise user_not_found()
    changes_self_state = (data.is_blocked is True) or (
        data.role is not None and data.role != user.role
    )
    if user.id == actor.id and changes_self_state:
        raise cannot_modify_self()
    if data.is_blocked is not None:
        user.is_blocked = data.is_blocked
    if data.role is not None:
        user.role = data.role
    await session.commit()
    return user


async def admin_delete_user(session: AsyncSession, actor: User, user_id: uuid.UUID) -> None:
    user = await get_by_id(session, user_id)
    if user is None:
        raise user_not_found()
    if user.id == actor.id:
        raise cannot_modify_self()
    await delete_user(session, user)
