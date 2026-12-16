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
| `EMAIL_BACKEND`, `SMS_BACKEND` | `console` | See Reminders |
| `WORKER_POLL_INTERVAL_SECONDS` | 15 | Worker polling period |
| `WORKER_BATCH_SIZE` | 50 | Notifications per worker cycle |
| `NOTIFICATION_MAX_ATTEMPTS` | 5 | Delivery attempts before `failed` |
| `SMS_DAILY_LIMIT` | 20 | SMS per user per day |
| `APP_NAME` | `MeetOn` | Name used in messages |
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | empty | See Video conferences, set all three or none |
| `LIVEKIT_API_URL` | derived from `LIVEKIT_URL` | Server API address when it differs from the public one |
| `LIVEKIT_TOKEN_TTL_SECONDS` | 7200 | Lifetime of a join token |

## Reminders (email and SMS)

Every user gets reminders for events in their personal calendar. Settings are per user:

| Field | Default | Description |
| --- | --- | --- |
| `notifyEmail` | true | Send reminders to the account email |
| `notifySms` | false | Send reminders by SMS, needs `phone` |
| `phone` | null | International format, for example `+380671234567` (spaces, dashes and brackets are stripped) |
| `reminderMinutes` | 30 | How long before the event to remind, 1 to 10080 |
| `locale` | `uk` | Message language, `uk` or `en` |
| `timezone` | `UTC` | IANA timezone used for the time in messages, for example `Europe/Kyiv` |

`GET` and `PATCH /users/me/notification-settings` read and change them. Changing settings reschedules reminders for all future events. Already sent reminders are never repeated.

How it works:

- Creating an event writes one row per enabled channel to the `notifications` table with the time to send. An event that starts inside the reminder window is sent immediately; events in the past are ignored. Deleting an event or a user removes pending rows.
- A separate `worker` process (`python -m app.worker`, a service in `docker-compose.yml`) polls the table every `WORKER_POLL_INTERVAL_SECONDS`, takes due rows with `FOR UPDATE SKIP LOCKED` (several workers can run side by side) and sends them.
- A failed send is retried with exponential backoff (2, 4, 8, 16 minutes) up to `NOTIFICATION_MAX_ATTEMPTS`, then the row becomes `failed`. Rows are skipped when the event is already over, the phone is missing or the user's daily SMS limit (`SMS_DAILY_LIMIT`, counted in Redis) is reached, and cancelled when the user is blocked or disabled the channel.

Providers are chosen by configuration:

| Variable | Values | Notes |
| --- | --- | --- |
| `EMAIL_BACKEND` | `console` (default), `smtp` | `smtp` needs `SMTP_HOST` and `SMTP_FROM`, optionally `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_PORT`, `SMTP_STARTTLS`, `SMTP_USE_TLS` |
| `SMS_BACKEND` | `console` (default), `twilio`, `clicksend` | `twilio` needs `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN` and `TWILIO_FROM_NUMBER` or `TWILIO_MESSAGING_SERVICE_SID`; `clicksend` needs `CLICKSEND_USERNAME` and `CLICKSEND_API_KEY`, optionally `CLICKSEND_FROM` (sender name) |

The `console` backends only write the message to the worker log, which is enough for local development. Phone numbers are not verified yet, so before enabling SMS in production add confirmation by a code.

Run the worker locally with `uv run python -m app.worker`.

## Video conferences (LiveKit)

Media goes through LiveKit; the backend issues join tokens, closes rooms and keeps the participant list in sync. LiveKit Cloud and a self-hosted server use the same settings.

Flow for a client:

1. `POST /conferences/{id}/token` for a live conference returns `{ token, url, roomName, identity, expiresAt }`.
2. Connect a LiveKit SDK (`livekit_client` for Flutter) to `url` with `token`.
3. The host (or an admin) can call `POST /conferences/{id}/end`. The conference becomes `ended` and the room is closed, which disconnects everyone. Deleting a conference closes its room too.

The room name is `conference-<conference id>` and the participant identity is the user id. Hosts and admins join as room admins. A token never outlives `endAt`.

Participants: the webhook `POST /livekit/webhook` (signature checked with the API secret) adds and removes users in `participantIds` on `participant_joined`, `participant_left` and `room_finished`. The existing `join` and `leave` calls keep working.

LiveKit Cloud: create a project, then set in `.env`

```
LIVEKIT_URL=wss://<project>.livekit.cloud
LIVEKIT_API_KEY=...
LIVEKIT_API_SECRET=...
```

and add `https://<public api host>/api/livekit/webhook` in the project settings under Webhooks.

Self-hosted, in Docker Compose (service `livekit`, enabled by a profile):

```
LIVEKIT_URL=ws://localhost:7880
LIVEKIT_API_URL=http://livekit:7880
LIVEKIT_API_KEY=devkey
LIVEKIT_API_SECRET=<random string of at least 32 characters>
```

```sh
docker compose --profile livekit up --build
```

Compose configures the webhook automatically. For a phone or another machine set `LIVEKIT_NODE_IP` to the host LAN address and `LIVEKIT_URL` to the same address. Without these variables the token endpoint answers `503 livekitNotConfigured` and the rest of the API is unaffected.

## Auth

- `POST /auth/login` and `POST /auth/register` return `{ token, refreshToken, user }`. `token` is a short-lived JWT used as `Authorization: Bearer <token>`.
- Every token carries a session id. The session lives in Redis, so `POST /auth/logout` revokes access and refresh tokens at once.
- `POST /auth/refresh` with `{ refreshToken }` rotates the refresh token. Reusing an old refresh token revokes the whole session.
- Blocked users are rejected on every request. Failed logins are rate limited in Redis.
- Passwords are hashed with Argon2id.

## Endpoints

All paths are under `/api`. JSON uses camelCase. Errors have the shape `{ "message": "...", "code": "..." }`, where `code` matches the frontend `AppError` names (`invalidCredentials`, `accountBlocked`, `emailTaken`, `emailInUse`, `notAuthenticated`, `userNotFound`, `conferenceNotFound`, `conferenceNotStarted`, `endBeforeStart`) plus `forbidden`, `conferenceEnded`, `eventNotFound`, `cannotModifySelf`, `tooManyAttempts`, `phoneRequired`, `livekitNotConfigured`, `invalidWebhook`, `validation`.

| Method | Path | Description |
| --- | --- | --- |
| POST | `/auth/register` | Register |
| POST | `/auth/login` | Login |
| POST | `/auth/refresh` | Rotate tokens |
| POST | `/auth/logout` | Revoke session |
| GET | `/users/me` | Current user |
| PATCH | `/users/me` | Update `name`, `email`, `bio` |
| GET | `/users/me/notification-settings` | Reminder settings |
| PATCH | `/users/me/notification-settings` | Update reminder settings |
| DELETE | `/users/me` | Delete account with its events and hosted conferences |
| GET | `/admin/users` | List users (admin) |
| POST | `/admin/users` | Create user (admin) |
| PATCH | `/admin/users/{id}` | Set `isBlocked` or `role` (admin) |
| DELETE | `/admin/users/{id}` | Delete user (admin) |
| GET | `/conferences` | List conferences ordered by start |
| POST | `/conferences` | Create; no `startAt` or past `startAt` starts it immediately |
| POST | `/conferences/{id}/join` | Join a live conference |
| POST | `/conferences/{id}/leave` | Leave |
| POST | `/conferences/{id}/token` | LiveKit join token for a live conference |
| POST | `/conferences/{id}/end` | End now and close the room (host or admin) |
| POST | `/livekit/webhook` | LiveKit webhook, signed by LiveKit |
| PATCH | `/conferences/{id}` | Set `reminderEnabled` (host or admin) |
| DELETE | `/conferences/{id}` | Delete (host or admin) |
| GET | `/events?userId=` | Own events, any user's for admin |
| POST | `/events` | Create event |
| DELETE | `/events/{id}` | Delete event (owner or admin) |
| GET | `/health` | Database and Redis check |

Notes:

- Scheduled conferences become `live` once `startAt` passes, and live conferences with `endAt` become `ended`. This happens on read.
- Datetimes are returned in UTC with a `Z` suffix. Input without a timezone is treated as UTC, so the client should send `toUtc().toIso8601String()` and call `toLocal()` when displaying.
- Conference `reminderEnabled` is stored only; reminders are sent for personal calendar events.
