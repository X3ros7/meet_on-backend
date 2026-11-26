from app.schemas.common import CamelModel
from app.schemas.user import Email, Name, Password, UserOut


class RegisterRequest(CamelModel):
    name: Name
    email: Email
    password: Password


class LoginRequest(CamelModel):
    email: str
    password: str


class RefreshRequest(CamelModel):
    refresh_token: str


class AuthResponse(CamelModel):
    token: str
    refresh_token: str
    user: UserOut


class TokenPairResponse(CamelModel):
    token: str
    refresh_token: str
