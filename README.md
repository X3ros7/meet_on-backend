# MeetOn Backend

REST API for the MeetOn Flutter app. It implements the contract used by `ApiClient` / `api_repositories.dart` and the business rules of the frontend mock repositories.

Stack: Python 3.12, FastAPI, SQLAlchemy 2 (async), PostgreSQL, Alembic, Redis, JWT, uv, Docker Compose, pytest, GitHub Actions.

## Quick start (Docker)

```sh
cp .env.example .env
docker compose up --build -d
```

- API: `http://localhost:8080/api`
- Swagger UI: `http://localhost:8080/api/docs`
- Health: `http://localhost:8080/api/health`

The container applies Alembic migrations on start. With `SEED_DEMO_DATA=true` (default in `.env.example`) an empty database is filled with the same data as the frontend mocks.

| Email | Password | Role |
| --- | --- | --- |
| admin@meeton.app | Admin123 | admin |
| user@meeton.app | User1234 | user |
| vlad@meeton.app | Vlad1234 | user |
| olex@meeton.app | Olex1234 | user |
| blocked@meeton.app | Block1234 | user (blocked) |

Frontend:

```sh
flutter run --dart-define=DATA_SOURCE=api --dart-define=API_BASE_URL=http://localhost:8080/api
```

## Local development

```sh
uv sync
cp .env.example .env
docker compose up -d db redis
```

Set in `.env` for local runs:

```
DATABASE_URL=postgresql+asyncpg://meeton:change-me@localhost:5432/meeton
REDIS_URL=redis://localhost:6379/0
```

`docker-compose.yml` does not publish the db and redis ports; add `ports` to those services or run your own instances.

```sh
uv run alembic upgrade head
uv run python -m app.scripts.seed
uv run uvicorn app.main:create_app --factory --reload --port 8080
```

New migration after model changes:

```sh
uv run alembic revision --autogenerate -m "describe change"
```

## Tests

```sh
uv run pytest
```

By default tests run on in-memory SQLite and fakeredis. To run on PostgreSQL set `TEST_DATABASE_URL` (the schema is dropped and recreated for every test, use a dedicated database):

```sh
TEST_DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/meeton_test uv run pytest
```

Lint: `uv run ruff check . && uv run ruff format --check .`

CI (`.github/workflows/ci.yml`): lint, migrations (upgrade, check, downgrade) and tests against PostgreSQL and Redis services, Docker build and compose smoke test.

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `DATABASE_URL` | required | `postgresql+asyncpg://...` |
| `REDIS_URL` | required | `redis://...` |
| `SECRET_KEY` | required | JWT signing key, at least 32 characters |
| `ACCESS_TOKEN_TTL_MINUTES` | 30 | Access token lifetime |
| `REFRESH_TOKEN_TTL_DAYS` | 30 | Refresh token and session lifetime |
| `LOGIN_MAX_ATTEMPTS` | 5 | Failed logins per IP and email before 429 |
| `LOGIN_WINDOW_SECONDS` | 900 | Failed login counting window |
| `CORS_ORIGINS` | `*` | Comma separated list |
| `RUN_MIGRATIONS` | true | Docker entrypoint only |
| `SEED_DEMO_DATA` | false | Docker entrypoint only, skipped when users exist |

## Auth

- `POST /auth/login` and `POST /auth/register` return `{ token, refreshToken, user }`. `token` is a short-lived JWT used as `Authorization: Bearer <token>`.
- Every token carries a session id. The session lives in Redis, so `POST /auth/logout` revokes access and refresh tokens at once.
- `POST /auth/refresh` with `{ refreshToken }` rotates the refresh token. Reusing an old refresh token revokes the whole session.
- Blocked users are rejected on every request. Failed logins are rate limited in Redis.
- Passwords are hashed with Argon2id.

## Endpoints

All paths are under `/api`. JSON uses camelCase. Errors have the shape `{ "message": "...", "code": "..." }`, where `code` matches the frontend `AppError` names (`invalidCredentials`, `accountBlocked`, `emailTaken`, `emailInUse`, `notAuthenticated`, `userNotFound`, `conferenceNotFound`, `conferenceNotStarted`, `endBeforeStart`) plus `forbidden`, `conferenceEnded`, `eventNotFound`, `cannotModifySelf`, `tooManyAttempts`, `validation`.

| Method | Path | Description |
| --- | --- | --- |
| POST | `/auth/register` | Register |
| POST | `/auth/login` | Login |
| POST | `/auth/refresh` | Rotate tokens |
| POST | `/auth/logout` | Revoke session |
| GET | `/users/me` | Current user |
| PATCH | `/users/me` | Update `name`, `email`, `bio` |
| DELETE | `/users/me` | Delete account with its events and hosted conferences |
| GET | `/admin/users` | List users (admin) |
| POST | `/admin/users` | Create user (admin) |
| PATCH | `/admin/users/{id}` | Set `isBlocked` or `role` (admin) |
| DELETE | `/admin/users/{id}` | Delete user (admin) |
| GET | `/conferences` | List conferences ordered by start |
| POST | `/conferences` | Create; no `startAt` or past `startAt` starts it immediately |
| POST | `/conferences/{id}/join` | Join a live conference |
| POST | `/conferences/{id}/leave` | Leave |
| PATCH | `/conferences/{id}` | Set `reminderEnabled` (host or admin) |
| DELETE | `/conferences/{id}` | Delete (host or admin) |
| GET | `/events?userId=` | Own events, any user's for admin |
| POST | `/events` | Create event |
| DELETE | `/events/{id}` | Delete event (owner or admin) |
| GET | `/health` | Database and Redis check |

Notes:

- Scheduled conferences become `live` once `startAt` passes, and live conferences with `endAt` become `ended`. This happens on read.
- Datetimes are returned in UTC with a `Z` suffix. Input without a timezone is treated as UTC, so the client should send `toUtc().toIso8601String()` and call `toLocal()` when displaying.
- `reminderEnabled` is stored only; no reminder emails are sent yet.
