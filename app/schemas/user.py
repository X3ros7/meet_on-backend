import re
import uuid
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, StringConstraints

from app.models.user import UserRole
from app.schemas.common import CamelModel

_EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+(\.[\w-]+)*\.[a-zA-Z]{2,}$")
_LETTER_RE = re.compile(r"[A-Za-zА-Яа-яІіЇїЄєҐґ]")
_DIGIT_RE = re.compile(r"\d")


def _check_email(value: str) -> str:
    if not _EMAIL_RE.match(value):
        raise ValueError("Invalid email address")
    return value


def _check_password(value: str) -> str:
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters")
    if len(value) > 128:
        raise ValueError("Password must be at most 128 characters")
    if not _LETTER_RE.search(value):
        raise ValueError("Password must contain at least one letter")
    if not _DIGIT_RE.search(value):
        raise ValueError("Password must contain at least one digit")
    return value


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=50)]
Email = Annotated[
    str,
    StringConstraints(strip_whitespace=True, max_length=255),
    AfterValidator(_check_email),
]
Password = Annotated[str, AfterValidator(_check_password)]
Bio = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]


class UserOut(CamelModel):
    id: uuid.UUID
    name: str
    email: str
    role: UserRole
    is_blocked: bool
    bio: str
    created_at: datetime


class ProfileUpdate(CamelModel):
    name: Name
    email: Email
    bio: Bio = ""


class AdminUserCreate(CamelModel):
    name: Name
    email: Email
    password: Password
    role: UserRole = UserRole.user


class AdminUserUpdate(CamelModel):
    is_blocked: bool | None = None
    role: UserRole | None = None
