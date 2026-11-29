# Phase 3 Backend Guide

This guide takes you through Phase 3 (Backend Foundation): starting the FastAPI application, looking at it in Swagger UI, signing in as a guest and as a registered user, renewing a session, running the tests and the style check. It is written for the development PC described in [setup_windows.md](setup_windows.md) and follows the rules of [phase2_database_guide.md](phase2_database_guide.md): every command is run by you, from the project root, in Windows PowerShell, with `.venv` active. Names and versions come from [architecture.md](architecture.md); the tables and the rules of the service layer come from [database_design.md](database_design.md). If this guide disagrees with either, they win and this guide is corrected.

**What was run, and when.** This guide was written on 15 November 2026 from the code that exists, after that code had been run. Unlike the Phase 2 guide, it does not describe expected output from the design: every output block below was copied from a real run on the development PC on 15 November 2026 (shortened where marked with `...`, with empty lines removed, and in step 5 laid out in columns). The log lines carry UTC times, so they show 14 November, 16:50 and later; that is 15 November, 00:50, in Malaysia.

How to read the output blocks:

| Wording | Meaning |
|---|---|
| "Seen" | The output was produced on this PC on 15 November 2026. Ids, times and durations will differ on your run; status codes, error codes and the wording of log lines will not |
| "Seen in test mode" | The same, and the API was started with `APP_ENV=test` on port `8012`, so it used the database `causeway_traffic_test`. Every server run of this guide was made that way: the workflow that built Phase 3 is not allowed to start the API against the development database |
| "Not run here" | A command or a situation that was not tried while this guide was written. The step says what to expect and why |

No token, password or password hash is shown anywhere in this guide. Do not paste one into `DEVELOPMENT_STATUS.md`, a commit message or a chat either.

## 1. What this phase builds, and why

Phase 2 gave you 19 tables. Phase 3 puts a running program in front of them: the API. From now on there is one tested place where every later endpoint is added, and the Flutter app (Phase 9) will talk only to this API, never to PostgreSQL and never to an external service. Nothing in this phase calls an external service.

| Piece | What it is | Why it is needed |
|---|---|---|
| The application | `backend\app\main.py`, served by `uvicorn app.main:app` | The process the app will talk to. It checks its own configuration when it starts |
| Routers | `backend\app\api\v1\` | The 15 endpoints of this phase, in four groups: health, auth, users, traffic. All paths start with `/api/v1` |
| Dependencies | `backend\app\api\deps.py` | The pieces every endpoint shares: one database session per request, one timestamp per request, "who is the signed-in user" |
| Schemas | `backend\app\schemas\` | The exact shape of every request and response body (pydantic). A body that does not fit is refused with a 422 before any of your code runs |
| Services | `backend\app\services\` | The decisions: may this login succeed, is this refresh token still good, what does a guest upgrade change. A service commits the transaction |
| Repositories | `backend\app\repositories\` | Every SQL statement, one small function each. A repository never decides and never commits |
| Security | `backend\app\core\security.py` | Password hashing (Argon2id), access tokens (JWT), refresh-token values, e-mail checking |
| Errors and logging | `backend\app\core\errors.py`, `logging.py` | One JSON shape for every error, and log lines that never contain a secret |
| Request limits | `backend\app\core\request_limits.py` | Three protections found necessary by a review that ran the finished API: a body-size limit, a waiting line, and a catch for late errors |
| Tests | 22 files `backend\tests\test_api_*.py` | 740 tests of the API, next to the 944 database tests of Phase 2 |

Three terms used throughout:

- **Endpoint**: one method on one path, for example `POST /api/v1/auth/login`.
- **Token**: a text the app sends to prove who it is. This API uses two kinds (section 5).
- **Guest**: a real account without e-mail address and password. The app creates one on first start so that settings have an owner before the user decides to register.

## 2. What must already work (from Phase 2)

| Phase 2 result | What Phase 3 needs from it | Quick check |
|---|---|---|
| The editable install (`python -m pip install -e backend`) | `uvicorn`, `pytest` and `python -c` must be able to `import app` | Step 1 below |
| The `db` service is healthy | Every endpoint except `GET /health` uses PostgreSQL | `docker compose ps` shows `db` as `healthy` |
| Migration `0001` applied and `seed.sql` loaded in the development database | `users`, `refresh_tokens`, `user_preferences`, `notification_settings` and the four `locations` rows | `alembic -c backend\alembic.ini current` prints `0001 (head)` (Phase 2 guide, step 5; not run again here) |
| `.env` with your password in the three database URLs, using `127.0.0.1` | The API reads the same `.env` through `backend\app\core\config.py` | The Phase 2 tests passed |

**Nothing new is installed in this phase.** FastAPI, Uvicorn, PyJWT and pwdlib were already in `backend\requirements.txt`. No table, column or migration was added either: Phase 3 uses the schema exactly as Phase 2 created it.

## 3. The files of this phase

```text
backend/
|-- app/
|   |-- main.py                     the application, its start-up tasks, the logging middleware, CORS
|   |-- core/
|   |   |-- config.py               (Phase 2) settings read from .env
|   |   |-- security.py             passwords, access tokens, refresh-token values, e-mail check
|   |   |-- errors.py               the error classes and the one error shape
|   |   |-- logging.py              log set-up and the safe form of a request path
|   |   `-- request_limits.py       body-size limit, waiting line, catch for late errors
|   |-- api/
|   |   |-- deps.py                 session, request time, bearer token, current user, role checks
|   |   `-- v1/
|   |       |-- router.py           puts the four routers under /api/v1
|   |       |-- health.py  auth.py  users.py  traffic.py
|   |-- schemas/
|   |   |-- common.py  auth.py  users.py  traffic.py
|   |-- services/
|   |   |-- auth.py  users.py  traffic.py
|   `-- repositories/
|       |-- users.py  refresh_tokens.py  preferences.py  locations.py
|       `-- traffic_records.py      (Phase 2)
`-- tests/
    |-- api_fixtures.py             fixtures and helpers of the API tests
    `-- test_api_*.py               22 test files (section 8)
```

| Path | Purpose |
|---|---|
| `backend\app\main.py` | `create_app()` builds the application and connects to nothing. The "lifespan" function runs once when the server starts: it sets up logging, checks the JWT settings, runs the database-mode guard and deletes expired refresh tokens |
| `backend\app\core\security.py` | `hash_password` and `verify_password` (Argon2id through pwdlib, at most two computations at once), `create_access_token` and `decode_access_token` (HS256 through PyJWT), `generate_refresh_token` and `hash_refresh_token`, `normalize_email`, and the start-up check of the JWT settings |
| `backend\app\core\errors.py` | `AppError` and one subclass per error the API raises on purpose, the handlers that turn every error into the one JSON shape, and `describe_exception`, the only text about an exception that may be logged |
| `backend\app\core\logging.py` | `configure_logging` (one handler on the logger `app`, time in UTC) and `safe_path`, which makes a request path harmless before it is written to a log line |
| `backend\app\core\request_limits.py` | `RequestLimitsMiddleware`: a body larger than 16 KiB is answered with 413; at most 15 requests are inside the application at once and the rest wait in line; an error raised after the answer was sent is logged by its class name only |
| `backend\app\api\deps.py` | `DbSession`, `RequestTime`, `CurrentUser`, `OptionalCurrentUser`, `RegisteredUser` and `require_roles(...)`. The users row is read in every request; the role and the guest flag come from that row, never from the token |
| `backend\app\api\v1\router.py` | The prefix `/api/v1` and the four `include_router` lines |
| `backend\app\api\v1\health.py` | `GET /health` (no database) and `GET /health/database` (`SELECT 1`, with the measured time) |
| `backend\app\api\v1\auth.py` | The six auth endpoints. Each function calls one service function and shapes the answer |
| `backend\app\api\v1\users.py` | Profile, preferences and notification settings, each with `GET` and `PUT` |
| `backend\app\api\v1\traffic.py` | `GET /traffic/checkpoints` |
| `backend\app\schemas\common.py` | The error schemas, the value lists as types (role, direction and so on), `UserResponse`, the two health responses |
| `backend\app\schemas\auth.py` | `RegisterRequest`, `LoginRequest`, `RefreshTokenRequest`, `TokenResponse`. Passwords and tokens are left out of `repr()` |
| `backend\app\schemas\users.py` | `ProfileUpdate`, `PreferencesUpdate`, `NotificationSettingsUpdate` and their responses. Booleans and minutes are strict JSON types |
| `backend\app\schemas\traffic.py` | `CheckpointResponse`, `PairedCheckpoint`, `CheckpointListResponse` |
| `backend\app\services\auth.py` | `create_guest`, `register` (new account or guest upgrade), `login`, `refresh_session`, `logout`, `deactivate_user`. The rotation and reuse rules live here |
| `backend\app\services\users.py` | Reads and updates of the profile, the preferences and the notification settings |
| `backend\app\services\traffic.py` | `list_checkpoints` |
| `backend\app\repositories\users.py` | Look-up by id and by e-mail, guest and registered inserts, the guest upgrade `UPDATE`, `touch_last_login`, `set_user_inactive` |
| `backend\app\repositories\refresh_tokens.py` | The locking `SELECT ... FOR NO KEY UPDATE OF users`, insert, mark used, the three revocations, the start-up purge |
| `backend\app\repositories\preferences.py` | The two upserts (`INSERT ... ON CONFLICT DO UPDATE`), which set `updated_at` themselves |
| `backend\app\repositories\locations.py` | The checkpoints with their paired checkpoint |
| `backend\tests\api_fixtures.py` | The fixtures that tie a test request to the test's own database transaction, and helpers such as `assert_status` that never print a token |

Read at least three of these from top to bottom before the viva: `services\auth.py` (you will be asked how the session renewal works), `api\deps.py` and `core\security.py`. Each file starts with a comment that says what it is for.

## 4. How a request flows

Every request goes through the same layers, in one direction only:

```text
uvicorn
  -> CORS (only when CORS_ALLOWED_ORIGINS is set)
  -> RequestLimitsMiddleware     body size, waiting line          app/core/request_limits.py
  -> log_request                 timing, one log line, catch-all  app/main.py
  -> router                      which function handles the path  app/api/v1/*.py
  -> schema                      is the body valid?               app/schemas/*.py
  -> dependencies                session, time, current user      app/api/deps.py
  -> service                     the decision, and the commit     app/services/*.py
  -> repository                  one SQL statement each           app/repositories/*.py
  -> database                    PostgreSQL
```

The rules that keep the layers apart:

- A **router** function never runs a query and never commits. It calls one service function.
- A **service** decides and commits exactly once, as its last database action. It runs no SQL of its own.
- A **repository** runs one statement, may `flush()`, and never commits and never raises an HTTP error.
- There is **one database session per request** and **one timestamp per request**. Every column a request writes carries that same time.

Why it is built this way: when a login behaves wrongly you know where to look. The path is wrong: router. The body is refused: schema. The wrong account is let in: service. The wrong rows are read: repository.

### Worked example: a login

The app sends `POST /api/v1/auth/login` with the body `{"email": "...", "password": "..."}`.

| # | Where | What happens |
|---|---|---|
| 1 | `request_limits.py` | The body is under 16 KiB, and fewer than 15 requests are inside the application, so the request is let in |
| 2 | `main.py`, `log_request` | The clock is started |
| 3 | `api\v1\router.py`, `auth.py` | `/api/v1` + `/auth` + `/login` leads to the function `login` |
| 4 | `schemas\auth.py`, `LoginRequest` | The body must have exactly the keys `email` and `password`. The address is stripped and lower-cased. An extra key or a missing one ends here as a 422 |
| 5 | `api\deps.py` | `get_db` opens the session of this request (`DbSession`); `get_now` fixes its timestamp (`RequestTime`). A login needs no current user |
| 6 | `services\auth.py`, `login` | The service takes over |
| 6a | service | An address that is not printable ASCII can belong to nobody and is not sent to the database at all |
| 6b | `repositories\users.py`, `get_user_by_email` | `SELECT ... FROM users WHERE lower(email) = :email` |
| 6c | `core\security.py`, `verify_password` | Argon2id check of the password against the stored hash. If there is no such user, a dummy hash is checked instead, so both cases take the same time. Wrong: 401 `invalid_credentials`, the same answer for both |
| 6d | service | An inactive account is refused with 401 `account_inactive`; only someone who knows the password learns that |
| 6e | `repositories\users.py`, `touch_last_login` | `UPDATE users SET last_login_at = :now ... WHERE id = :id AND is_active`. This locks the users row and checks once more that the account is still active |
| 6f | `core\security.py`, `repositories\refresh_tokens.py` | A new refresh token is generated; only its SHA-256 hash is inserted into `refresh_tokens`, with a new `family_id`. The access token is signed |
| 6g | service | `session.commit()`, then one log line |
| 7 | `api\v1\auth.py` | The four values become a `TokenResponse`; the header `Cache-Control: no-store` is added |
| 8 | `deps.py`, `main.py` | The session is closed. `log_request` writes the request line |

Seen in test mode, for a correct login and for a wrong password:

```text
2026-11-14 16:51:32,206 INFO app.services.auth login succeeded user_id=8a4b1847-... family_id=9625634d-...
2026-11-14 16:51:32,208 INFO app.main POST /api/v1/auth/login -> 200 (134 ms)

2026-11-14 16:51:32,058 WARNING app.services.auth login failed case=wrong_password user_id=8a4b1847-...
2026-11-14 16:51:32,068 INFO app.main POST /api/v1/auth/login -> 401 (180 ms)
```

Two things to notice. The log names the user by id only: no e-mail address, no password, no token. And a login takes over a tenth of a second: that is the Argon2id computation, and its slowness is the protection against guessing passwords.

## 5. The authentication design in plain words

### 5.1 Passwords

- A password is 8 to 128 characters and is used exactly as typed. There are no "one digit, one symbol" rules: length protects better than a forced pattern.
- The database stores only an **Argon2id hash** of it, made by the library pwdlib. A hash cannot be turned back into the password. The password itself exists only inside the one request that carries it; it is never stored, logged or returned.
- At most two hash computations run at the same moment. Each needs about 64 MiB of memory; without the limit, forty logins at once would ask for about 2.5 GiB. Under a flood of logins the API therefore gets slow instead of being killed.
- The e-mail address is stripped, lower-cased and checked by the project's own pattern (ASCII only). `User@Example.com` and `user@example.com` are the same account.

### 5.2 The access token

- An **access token** is a JWT: a signed text in three parts. It is signed with HS256 and the secret `JWT_SECRET_KEY` from `.env`, through PyJWT.
- It carries exactly three claims: `sub` (the user's id), `iat` (when it was issued) and `exp` (when it expires). It lives `ACCESS_TOKEN_EXPIRE_MINUTES` (30 minutes).
- The app sends it in the header `Authorization: Bearer <access token>`, never in a URL.
- The token says **who** the caller is. **What** the caller may do is read from the `users` row in every request: the role, the guest flag and the active flag are not in the token. So a changed role or a deactivated account takes effect at the very next request, and a forged claim such as `"role": "admin"` gains nothing, because no code reads it.

### 5.3 The refresh token: rotation, and what happens on reuse

- A **refresh token** is not a JWT. It is 43 random characters (`secrets.token_urlsafe(32)`) with no readable content. It lives `REFRESH_TOKEN_EXPIRE_DAYS` (60 days).
- The database stores only its **SHA-256 hash**, in the table `refresh_tokens`. Someone who copies the table cannot use it.
- When the access token has expired, the app sends the refresh token to `POST /auth/refresh` and receives a **new access token and a new refresh token**. This is called **rotation**: the token that was presented is marked used, and its successor gets a fresh 60 days. All tokens that descend from one sign-in share a `family_id`.

What happens when a token is presented a second time:

| Situation | Answer | What the server does |
|---|---|---|
| A fresh, unused token | 200, a new pair | Marks it used, inserts the successor |
| The **last used** token again, while its successor was never used | 200, another new pair | Inserts one more successor and writes the log line `refresh retry accepted ...`. Reason: the answer to the first refresh may have been lost on the way, and a guest must not lose the account because of one lost response |
| An **older** token, after a newer one of the same family was used | 401 `invalid_refresh_token` | **Reuse detected.** Two parties hold tokens of one family and the server cannot tell which is the real device, so it revokes **every** token of that family. The newest token is refused afterwards too. The user signs in again |
| A revoked token | 401 `invalid_refresh_token` | The family stays revoked |
| An expired token | 401 `invalid_refresh_token` | Nothing is changed |

Every refusal is the same 401 with the same message. The response never says which case it was; the log does.

Seen in test mode (the date is cut from each line and the ids are shortened). R0 is the refresh token of a login, R1 and R2 its successors. Four requests were sent: R0 (exchanged for R1), R1 (exchanged for R2), R0 again, and finally R2.

```text
16:51:32,245 INFO app.main POST /api/v1/auth/refresh -> 200 (32 ms)
16:51:32,294 INFO app.main POST /api/v1/auth/refresh -> 200 (39 ms)
16:51:32,321 WARNING app.services.auth refresh refused case=reuse user_id=8a4b1847-... family_id=9625634d-... family revoked rows=3
16:51:32,323 INFO app.main POST /api/v1/auth/refresh -> 401 (25 ms)
16:51:32,346 WARNING app.services.auth refresh refused case=revoked user_id=8a4b1847-... family_id=9625634d-... family revoked rows=0
16:51:32,348 INFO app.main POST /api/v1/auth/refresh -> 401 (20 ms)
```

The third request is the reuse: all three rows of the family were revoked. The fourth shows that R2, the newest token, is dead too.

And the lost-response retry: R0 was exchanged for R1, then R0 was sent again before R1 was ever used.

```text
16:57:58,893 INFO app.main POST /api/v1/auth/refresh -> 200 (37 ms)
16:57:58,927 INFO app.services.auth refresh retry accepted user_id=897465a5-... family_id=17d4fb24-... live_successors=2
16:57:58,929 INFO app.main POST /api/v1/auth/refresh -> 200 (32 ms)
```

Other rules worth knowing:

- **Logout** (`POST /auth/logout`) revokes the family of the token it is given, and only that family: other devices of the same account stay signed in. It always answers 204.
- Two refreshes of the same token that arrive at the same moment cannot both win: each first takes PostgreSQL's row lock on the owning `users` row, so the second one waits and then sees what the first one did.
- When the API starts it deletes the refresh tokens that have expired. If that clean-up fails, a warning is logged and the API starts all the same; no rule depends on it.
- Changing `JWT_SECRET_KEY` makes every access token invalid at once, but it does not end sessions: refresh tokens are not signed with it.

### 5.4 Guests, and the limits of a guest account

`POST /auth/guest` needs no body and no token. Each call creates a new `users` row with `is_guest = true`, no e-mail address and no password, and returns a pair of tokens. A guest may use every `/users/*` endpoint, so onboarding answers can be stored before registration.

A guest can register later: `POST /auth/register` sent **with the guest's access token** does not create a second account. It writes the e-mail address and the password hash into the **same `users` row**. The id does not change, so the preferences and notification settings stay attached. Every refresh token the guest had is revoked and a new pair is returned.

**The limits, to be stated in the app and in the report:**

- **A guest account is lost if its refresh token is lost.** That happens when the app is uninstalled, when its data is cleared, after 60 days without opening the app (`REFRESH_TOKEN_EXPIRE_DAYS`), on logout, and when the token family is revoked by reuse detection. A guest has no password, so there is no other way back in.
- **The unreachable row stays in the database.** The `users` row of a lost guest and its preferences are not deleted by anything in this phase.
- Only a registered account is durable. A guest can register at any time and keeps the same account.
- **A guest account belongs to whoever holds its tokens.** The holder of a valid guest access token can register the account under their own e-mail address; the original device is then signed out and starts a new guest. The tokens are the only proof of ownership a guest has.
- Logging in to an existing account from a guest session does not merge the guest's data into that account.

Limits of sessions in general:

- After a logout or a deactivation, an access token that was already issued keeps working until it expires (at most 30 minutes). Seen in test mode: after a family was revoked, `GET /auth/me` with the access token issued just before still answered 200.
- **The last-used refresh token can be exchanged any number of times** until it expires, each time for a new valid pair (the retry of the table above). A thief who holds exactly that token could do the same while the real device is not in use. Every such exchange is logged, and the theft is detected, with both sides signed out, when the real device next refreshes.
- Lowering `REFRESH_TOKEN_EXPIRE_DAYS` weakens reuse detection for tokens issued before the change.
- Nothing limits how often `/auth/guest`, `/auth/login`, `/auth/refresh` or `/auth/register` may be called (no rate limiting).

### 5.5 What is logged, and what never is

Logged: one line per request (method, path, status, duration), and one line per auth event with `user_id` and `family_id` as the only identifiers.

Never logged: a password, a password hash, an access token, a refresh token or its hash, an `Authorization` header, a request body, an e-mail address, the JWT secret, a database URL, or the text of a database error (that text contains the statement and its values; only the class name of the error is logged).

Seen: after the walk-through of step 7 the server's log files were searched for an `@`, for the start of a JWT and for `argon2`. There were no matches.

## 6. The endpoints

All paths are under `/api/v1`. Bodies are JSON. "Signed in" means: a valid access token of an active user, guest or registered, in the `Authorization` header.

| Method | Path | Who may call it | Success | Errors of its own (status `code`) |
|---|---|---|---|---|
| GET | `/health` | Anyone | 200 | none; it uses no database and answers while PostgreSQL is down |
| GET | `/health/database` | Anyone | 200 | 503 `database_unavailable` |
| POST | `/auth/guest` | Anyone | 201, a token pair | none |
| POST | `/auth/register` | Anyone (a new account), or a guest with its token (upgrade of that guest) | 201, a token pair | 422 `validation_error`; 409 `email_already_registered`; 409 `already_registered` (the token belongs to a registered user); 401 when a token was sent but is not usable (nothing is created) |
| POST | `/auth/login` | Anyone | 200, a token pair | 422 `validation_error`; 401 `invalid_credentials` (unknown e-mail or wrong password, the same answer); 401 `account_inactive` |
| GET | `/auth/me` | Signed in | 200, the user | the four sign-in errors below |
| POST | `/auth/refresh` | Anyone who holds a refresh token (sent in the body) | 200, a new token pair | 422 `validation_error`; 401 `invalid_refresh_token` for every other failure |
| POST | `/auth/logout` | Anyone who holds a refresh token (sent in the body) | 204, empty, also for an unknown token | 422 `validation_error` |
| GET | `/users/profile` | Signed in (guests too) | 200, the user | sign-in errors |
| PUT | `/users/profile` | Signed in (guests too) | 200, the user after the change | sign-in errors; 422 |
| GET | `/users/preferences` | Signed in (guests too) | 200; the defaults when nothing is stored yet | sign-in errors |
| PUT | `/users/preferences` | Signed in (guests too) | 200, the stored row | sign-in errors; 422, also for an unknown checkpoint code |
| GET | `/users/notification-settings` | Signed in (guests too) | 200; the defaults when nothing is stored yet | sign-in errors |
| PUT | `/users/notification-settings` | Signed in (guests too) | 200, the stored row | sign-in errors; 422 |
| GET | `/traffic/checkpoints` | Anyone | 200, the four checkpoints | none |

The four sign-in errors, all 401: `not_authenticated` (no `Authorization` header), `invalid_token` (the token is malformed, wrongly signed, or its user no longer exists), `token_expired`, `account_inactive`.

Possible on every endpoint: 404 `not_found` (unknown path), 405 `method_not_allowed`, 413 `payload_too_large` (body over 16 KiB), 503 `database_unavailable` (every endpoint except `GET /health`), 500 `internal_error`.

No endpoint of this phase is limited to registered users or to a role. The checks for that (`RegisteredUser`, `require_roles`) are built and tested now, because Phase 6 needs them.

A `PUT` replaces the whole resource: every key is required, and an unknown key is a 422. `/docs`, `/redoc` and `/openapi.json` are FastAPI's own documentation pages.

**The error shape.** Every error answer, whatever caused it, looks like this (seen):

```json
{"error":{"code":"invalid_credentials","message":"The e-mail address or the password is wrong.","details":[]}}
```

The app decides on `code`, never on `message`. `details` is always a list and is empty except for `validation_error`. The full list of the 17 codes is in `README.md`, "Error answers".

## 7. Step by step

Open PowerShell in the project root (the folder that contains `docker-compose.yml`). Start Docker Desktop and wait until its engine is running. Activate the virtual environment:

```powershell
.\.venv\Scripts\Activate.ps1
```

Seen: the command printed nothing, and afterwards `python` was `...\traffic_prediction_app\.venv\Scripts\python.exe`. If PowerShell refuses to run the script, see section 9, first row.

**Decide which database you want to try the API on.** This matters before step 3.

| You want | Do this in the PowerShell window, before starting the API | The API uses |
|---|---|---|
| A try-out whose accounts may disappear (recommended for your first run; it is how every output of this guide was produced) | `$env:APP_ENV = 'test'` | `causeway_traffic_test`. The next run of the tests empties it |
| The real development run | Nothing. `.env` says `APP_ENV=development` | `causeway_traffic`. Accounts you create stay there |

`$env:APP_ENV = 'test'` lasts until you close that PowerShell window or run `Remove-Item Env:APP_ENV`. While it is set, every command in that window (Alembic too) works on the test database.

### Step 1. Check that the application imports

```powershell
python -c "import app.main; print(app.main.app.title, app.main.app.version)"
```

Seen:

```text
Causeway Traffic Prediction API 0.1.0
```

What it shows: importing the application builds it, with all four routers, and connects to nothing. It works while Docker is stopped. If it raises `ModuleNotFoundError: No module named 'app'`, the editable install of Phase 2 (step 1 of that guide) is missing in this `.venv`.

### Step 2. Check that the database is running

```powershell
docker compose ps
```

Seen:

```text
NAME            IMAGE         COMMAND                  SERVICE   CREATED       STATUS                 PORTS
causeway-db-1   postgres:18   "docker-entrypoint.s..."   db        5 hours ago   Up 5 hours (healthy)   127.0.0.1:5432->5432/tcp
```

If no row is listed, start it with `docker compose up -d db` and repeat until the status says `healthy` (not run here: the container was already running; the command is the one of the Phase 2 guide, step 3).

### Step 3. Start the API

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`app.main:app` means "the object `app` in the module `app.main`". `127.0.0.1` and `8000` are the values of `API_HOST` and `API_PORT` in `.env.example`; uvicorn does not read `.env`, so they are given on the command line. The window is now busy: the server runs in it until you press `Ctrl+C`. Open a **second** PowerShell window for the commands of the later steps.

Seen in test mode (the command was run as `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8012` with `APP_ENV=test`; the server answered about one second after the command):

```text
INFO:     Started server process [11328]
INFO:     Waiting for application startup.
2026-11-14 16:50:52,231 INFO app.main API starting: app_env=test database_mode=test database=causeway_traffic_test
2026-11-14 16:50:52,672 INFO app.main database-mode guard passed: connected to 'causeway_traffic_test' in mode 'test'
2026-11-14 16:50:52,696 INFO app.main deleted 0 expired refresh token(s) at start-up
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:8012 (Press CTRL+C to quit)
```

The lines starting with `INFO:` are uvicorn's own. The three lines with a date are the application's start-up tasks, in their fixed order: the start line (the database is named by its name only, never by its URL), the database-mode guard, and the clean-up of expired refresh tokens.

The same command without `APP_ENV=test`, that is, against the development database, was run once after this guide was written (15 November 2026, port 8000, read-only requests only: the two health calls, the checkpoint list, `GET /auth/me` without a token and `/docs`; no account was created). The start-up lines seen:

```text
2026-11-14 17:19:33,006 INFO app.main API starting: app_env=development database_mode=real database=causeway_traffic
2026-11-14 17:19:33,324 WARNING app.core.security JWT_SECRET_KEY is still the placeholder of .env.example. Anyone who has read that file can sign access tokens for this API. Generate a random secret as described in .env.example before the API is reachable from another device.
2026-11-14 17:19:33,417 INFO app.main database-mode guard passed: connected to 'causeway_traffic' in mode 'real'
2026-11-14 17:19:33,439 INFO app.main deleted 0 expired refresh token(s) at start-up
```

The times are UTC. The warning line appears as long as `JWT_SECRET_KEY` in `.env` is still the placeholder. It means what it says: generate a secret with the command in the comment above `JWT_SECRET_KEY` in `.env.example` (not run here), paste it into `.env`, and start the API again.

**Reloading while you edit code.** Two more forms were tried and both started the same way:

```powershell
python -m uvicorn app.main:app --reload --reload-dir backend --host 127.0.0.1 --port 8000
uvicorn app.main:app --reload --app-dir backend --host 127.0.0.1 --port 8000
```

`--reload` restarts the server whenever a watched file changes. Seen for the first form: `Will watch for changes in these directories: ['C:\\...\\traffic_prediction_app\\backend']`. Seen for the second form: it watches the whole project folder (`['C:\\...\\traffic_prediction_app']`), so saving a document restarts the server too; `--app-dir backend` itself is not needed, because the package `app` is installed. Every restart runs the start-up tasks again. Use `--reload` only while developing, and without it for a demonstration.

Run the API as **one process**: do not add `--workers N` (`README.md`, "Running the API", says why).

### Step 4. Ask the two health endpoints

In the second PowerShell window:

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/health | ConvertTo-Json -Compress
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/health/database | ConvertTo-Json -Compress
```

Seen in test mode (port 8012):

```text
{"status":"ok","app_env":"test","demo_mode":false,"database_mode":"test","server_time":"2026-11-14T16:50:52.797412Z"}
{"status":"ok","database_mode":"test","latency_ms":7.4}
```

`latency_ms` is the measured time of one `SELECT 1` in this request, not a constant. In the server window each request adds a line such as `... INFO app.main GET /api/v1/health -> 200 (9 ms)`.

Use `127.0.0.1` in these addresses, not `localhost`. Measured on this PC: the same request took 0.03 s through `127.0.0.1` and 2.09 s through `localhost` (section 9).

### Step 5. Open the documentation page

Open `http://127.0.0.1:8000/docs` in a browser. This is Swagger UI, a page FastAPI builds from the code: it lists every endpoint and lets you call it.

Seen in test mode (`http://127.0.0.1:8012/docs`): the title "Causeway Traffic Prediction API" with the version 0.1.0, an **Authorize** button at the top right, and four groups:

```text
health    GET  /api/v1/health                        Is the API running?
          GET  /api/v1/health/database               Does the database answer?
auth      POST /api/v1/auth/guest                    Start as a guest
          POST /api/v1/auth/register                 Register an account, or upgrade the calling guest
          POST /api/v1/auth/login                    Sign in with e-mail and password
          GET  /api/v1/auth/me                       The signed-in user
          POST /api/v1/auth/refresh                  Exchange a refresh token for a new pair of tokens
          POST /api/v1/auth/logout                   Sign out this device
users     GET  /api/v1/users/profile                 Read the profile of the signed-in user
          PUT  /api/v1/users/profile                 Change the display name
          GET  /api/v1/users/preferences             Read the onboarding answers
          PUT  /api/v1/users/preferences             Store the onboarding answers
          GET  /api/v1/users/notification-settings   Read the alert settings
          PUT  /api/v1/users/notification-settings   Store the alert settings
traffic   GET  /api/v1/traffic/checkpoints           List the checkpoints
```

That is 15 endpoints on 12 paths. A small padlock marks the endpoints that read the access token. Below the groups, "Schemas" lists the 18 body shapes. This is the checklist item "`/docs` lists the routers".

### Step 6. Try guest, refresh, register and login in Swagger UI

Each call works the same way: click the endpoint, click **Try it out**, edit the body if there is one, click **Execute**, and read "Server response" below. Everything in this step was done once, in test mode, on 15 November 2026.

1. **`POST /api/v1/auth/guest`**, Execute. Seen: code 201, a body with the four keys `access_token`, `token_type`, `expires_in` (1800) and `refresh_token`, and the response header `cache-control: no-store`. Copy the value of `access_token` (without the quotation marks) and keep the `refresh_token` for point 4.
2. Click **Authorize**. The dialog "Available authorizations" shows "AccessToken (http, Bearer)". Paste the access token into "Value" and click Authorize. Seen: the dialog then shows "Authorized" and the value as `******`. Close it. From now on Swagger adds `Authorization: Bearer ...` to every call.
3. **`GET /api/v1/auth/me`**, Execute. Seen: code 200 and the guest:

   ```json
   {"id": "d2f8d289-...", "email": null, "display_name": null, "is_guest": true, "role": "user", "created_at": "2026-11-14T16:52:27.727396Z", "last_login_at": "2026-11-14T16:52:27.721955Z"}
   ```

4. **`POST /api/v1/auth/refresh`**. Swagger fills the body with a made-up example value; replace it with your refresh token: `{"refresh_token": "<the refresh token of point 1>"}`. Seen: code 200 and a new pair with a different refresh token.
5. **`POST /api/v1/auth/register`**. First click Execute without changing Swagger's example body. Seen: code 422, because the example address is the word `string`:

   ```json
   {"error": {"code": "validation_error", "message": "The request is not valid.", "details": [{"loc": ["body", "email"], "msg": "Value error, not a valid e-mail address", "type": "value_error"}]}}
   ```

   Then send a real body: an address of your own choice (an `example.com` address is fine; no mail is ever sent), a test password of at least 8 characters that you use nowhere else, and optionally a `display_name`. Seen: code 201 and a new pair. Because the page was still authorized with the guest's token, this was the **guest upgrade**, and the server window showed:

   ```text
   2026-11-14 16:54:41,895 INFO app.services.auth guest upgraded user_id=d2f8d289-... family_id=6e5c2e4a-... revoked_tokens=2
   ```

   `revoked_tokens=2`: the guest's two refresh tokens (points 1 and 4) stopped working. `GET /api/v1/auth/me` again, seen: the **same `id`** as in point 3, `"is_guest": false`, and the address in lower case although it was typed with capital letters.
6. **`POST /api/v1/auth/login`**. With Swagger's example body, seen: code 401 `invalid_credentials`. With the address and the password of point 5, seen: code 200 and a new pair.

Two things that surprise people here:

- While Swagger is authorized with the token of a **registered** user, `POST /auth/register` answers 409 `already_registered`. To register a brand-new account, click Authorize, then Logout, first.
- After 30 minutes the pasted access token has expired and every padlocked call answers 401 `token_expired`. Call `POST /auth/refresh` with your latest refresh token (or log in again) and Authorize with the new access token.

The roadmap also names Bruno or Postman for this manual check. Neither was used here; step 7 does the same calls from PowerShell instead.

### Step 7. The same calls from PowerShell (optional)

Useful when you want to repeat the check quickly. The tokens stay in variables and are never printed. The block below was run exactly as written, in test mode, with two differences: the port was `8012`, and the two lines that set `$email` and `$password` used a random address and a random password generated for that run.

```powershell
$base = 'http://127.0.0.1:8000/api/v1'

# A guest, and who the token belongs to.
$guest = Invoke-RestMethod -Method Post -Uri "$base/auth/guest"
$guest | Select-Object token_type, expires_in | Format-List
$headers = @{ Authorization = "Bearer $($guest.access_token)" }
Invoke-RestMethod -Uri "$base/auth/me" -Headers $headers | Format-List

# Store the onboarding answers of the guest.
$prefs = @{ commuter_type = 'daily_commuter'; usual_direction = 'MY_TO_SG'; preferred_checkpoint_code = 'WOODLANDS'; usual_travel_period = 'morning'; onboarding_completed = $true } | ConvertTo-Json
Invoke-RestMethod -Method Put -Uri "$base/users/preferences" -Headers $headers -ContentType 'application/json' -Body $prefs | ConvertTo-Json -Compress

# Exchange the refresh token for a new pair.
$new = Invoke-RestMethod -Method Post -Uri "$base/auth/refresh" -ContentType 'application/json' -Body (@{ refresh_token = $guest.refresh_token } | ConvertTo-Json)
$new | Select-Object token_type, expires_in | Format-List

# The checkpoints (no token needed).
(Invoke-RestMethod -Uri "$base/traffic/checkpoints").checkpoints | Select-Object id, code, country_code, crossing, has_camera_coverage, @{n='paired';e={$_.paired_checkpoint.code}} | Format-Table -AutoSize

# An error answer: PowerShell 5.1 raises an error for a 4xx status; this shows its body.
try { Invoke-RestMethod -Uri "$base/auth/me" } catch { "status $([int]$_.Exception.Response.StatusCode): $($_.ErrorDetails.Message)" }

# Register. Sent with the guest's token, this upgrades the guest: same id, no longer a guest.
$email = 'student@example.com'
$password = '<a test password of 8 or more characters that you use nowhere else>'
$body = @{ email = $email; password = $password; display_name = 'Student' } | ConvertTo-Json
$reg = Invoke-RestMethod -Method Post -Uri "$base/auth/register" -Headers $headers -ContentType 'application/json' -Body $body
(Invoke-RestMethod -Uri "$base/auth/me" -Headers @{ Authorization = "Bearer $($reg.access_token)" }) | Select-Object id, display_name, is_guest | Format-List

# Log in, log out, and try to renew the logged-out session.
$login = Invoke-RestMethod -Method Post -Uri "$base/auth/login" -ContentType 'application/json' -Body (@{ email = $email; password = $password } | ConvertTo-Json)
$login | Select-Object token_type, expires_in | Format-List
Invoke-RestMethod -Method Post -Uri "$base/auth/logout" -ContentType 'application/json' -Body (@{ refresh_token = $login.refresh_token } | ConvertTo-Json)
try { Invoke-RestMethod -Method Post -Uri "$base/auth/refresh" -ContentType 'application/json' -Body (@{ refresh_token = $login.refresh_token } | ConvertTo-Json) } catch { "status $([int]$_.Exception.Response.StatusCode): $($_.ErrorDetails.Message)" }
```

Seen (empty lines removed):

```text
token_type : bearer
expires_in : 1800

id            : 5b8b48d0-265d-42d4-a3b4-349f69e3c670
email         :
display_name  :
is_guest      : True
role          : user
created_at    : 2026-11-14T17:09:20.290310Z
last_login_at : 2026-11-14T17:09:20.261325Z

{"commuter_type":"daily_commuter","usual_direction":"MY_TO_SG","preferred_checkpoint_code":"WOODLANDS","usual_travel_period":"morning","onboarding_completed":true,"updated_at":"2026-11-14T17:09:20.412576Z"}

token_type : bearer
expires_in : 1800

id code        country_code crossing    has_camera_coverage paired
-- ----        ------------ --------    ------------------- ------
 1 WOODLANDS   SG           CAUSEWAY                   True JB_CIQ
 2 TUAS        SG           SECOND_LINK                True SECOND_LINK
 3 JB_CIQ      MY           CAUSEWAY                  False WOODLANDS
 4 SECOND_LINK MY           SECOND_LINK               False TUAS

status 401: {"error":{"code":"not_authenticated","message":"Sign in is required.","details":[]}}

id           : 5b8b48d0-265d-42d4-a3b4-349f69e3c670
display_name : Student
is_guest     : False

token_type : bearer
expires_in : 1800

status 401: {"error":{"code":"invalid_refresh_token","message":"The refresh token is not valid.","details":[]}}
```

What to read in it:

- The `id` after the registration is the id of the guest: the same `users` row.
- `POST /auth/logout` prints nothing: its answer is 204 with an empty body. The refresh afterwards is refused.
- The checkpoint table is read from the `locations` table in that request. `has_camera_coverage` is `False` for the two Malaysian checkpoints: every figure the app will show for them is an estimate inferred from the paired Singapore checkpoint, and must be labelled so.
- A password typed into a PowerShell command stays in that window's history. That is acceptable for a test password of a throw-away account, and for nothing else.

An earlier run of the same kind also showed: the stored preference was still `WOODLANDS` after the upgrade; the guest's old refresh token answered 401 `invalid_refresh_token` after it; a login with a wrong password answered 401 `invalid_credentials`.

One detail if you compare tokens: the access token holds its times in whole seconds, so a refresh in the same second as the login returns the same access-token text. The refresh token is different every time.

### Step 8. Look at what is stored

The roadmap's expected output for this phase is: "a registered user appears in `users` with a hash, not a password". After step 7 (or after registering in Swagger), ask the database. The commands below name the test database; write `causeway_traffic` instead if you ran the API in development mode.

```powershell
docker compose exec -T db psql -U causeway -d causeway_traffic_test -c "SELECT is_guest, role, email IS NOT NULL AS has_email, left(password_hash, 10) AS hash_starts_with, length(password_hash) AS hash_length FROM users;"
docker compose exec -T db psql -U causeway -d causeway_traffic_test -c "SELECT length(token_hash) AS hash_length, used_at IS NOT NULL AS used, revoked_at IS NOT NULL AS revoked, expires_at - created_at AS lifetime FROM refresh_tokens ORDER BY id;"
```

Seen in test mode, straight after the block of step 7:

```text
 is_guest | role | has_email | hash_starts_with | hash_length
----------+------+-----------+------------------+-------------
 f        | user | t         | $argon2id$       |          97
(1 row)

 hash_length | used | revoked | lifetime
-------------+------+---------+----------
          64 | t    | t       | 60 days
          64 | f    | t       | 60 days
          64 | f    | f       | 60 days
          64 | f    | t       | 60 days
(4 rows)
```

One user, although step 7 made a guest and then registered: the upgrade kept the row. `$argon2id$` is how an Argon2id hash begins.

The four token rows tell the story of step 7 in order. Row 1 is the guest's first token: used by the refresh, and revoked by the upgrade. Row 2 is its successor: never used, revoked by the upgrade. Row 3 came with the registration and is the only one still alive. Row 4 came with the login and was revoked by the logout. Every stored value is a 64-character hash. In another run of this step the table was also searched for the raw refresh token the API had returned: 0 rows.

### Step 9. See what the API does without a database

Not run here in this form: `docker compose stop db`, then the two health calls of step 4, then `docker compose up -d db`. Expect `GET /health` to keep answering 200 and `GET /health/database` to answer 503 after about five seconds.

What was run instead: the API was started in test mode with a database address on which nothing listens (a closed port), which is the same situation seen from the API. Seen:

```text
2026-11-14 16:56:41,854 INFO app.main API starting: app_env=test database_mode=test database=causeway_traffic_test
2026-11-14 16:56:47,185 WARNING app.main the database could not be reached at start-up (OperationalError sqlstate=None); the database-mode guard did not run on a live connection and will not be re-run while this process lives
2026-11-14 16:56:47,188 INFO app.main the clean-up of expired refresh tokens was skipped: no database connection
INFO:     Application startup complete.
2026-11-14 16:56:47,548 INFO app.main GET /api/v1/health -> 200 (9 ms)
2026-11-14 16:56:52,597 WARNING app.api.v1.health database health check failed (OperationalError sqlstate=None)
2026-11-14 16:56:52,601 INFO app.main GET /api/v1/health/database -> 503 (5019 ms)
```

and the answer of `GET /health/database`:

```json
{"error":{"code":"database_unavailable","message":"The database could not be reached.","details":[]}}
```

The API started (about five seconds later than usual, the time one connection attempt may take), `GET /health` answered, and the 503 names neither the host nor the database. The log names only the class of the error. Because the guard could not check a live connection, restart the API once the database is back.

### Step 10. Stop the API

Press `Ctrl+C` in the server window. (Not pressed here: the servers of this guide were started in the background and stopped by process id, as in the last row of section 9.) Then check that nothing listens on the port any more:

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
```

Seen (for port 8012, after each stop): no output.

If you set `APP_ENV` for the try-out, remove it now, so that later commands in this window use the development database again:

```powershell
Get-ChildItem Env:APP_ENV
Remove-Item Env:APP_ENV
```

Seen: the first command printed a small table with the name `APP_ENV` and the value `test`; after the second the variable was gone.

### Step 11. Run the tests

Stop an API that you started with `APP_ENV=test` first: the tests rebuild the test database at the start of every run (what happens when a server is still connected to it was not tried).

```powershell
python -m pytest backend\tests -q
```

What it does: the same command as in Phase 2. It now runs the 944 database tests and the 740 API tests. `conftest.py` puts the process into test mode before anything else, so the run uses `causeway_traffic_test` and nothing else; you do not set `APP_ENV` for it.

Seen (run as `.\.venv\Scripts\python.exe -m pytest backend\tests -q -p no:cacheprovider`; the extra option only stops pytest from writing a cache folder):

```text
............................                                             [100%]
...
1684 passed, 1 warning in 149.85s (0:02:29)
```

How to judge the result:

- **Every test passed, none skipped:** the only result that ticks the checklist.
- **1 warning:** `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead`. It comes from the test client, not from the project. Removing it needs a new package, which is not part of this phase.
- **Tests skipped or failed:** as in the Phase 2 guide, step 9.

Useful variants:

```powershell
python -m pytest backend\tests -m "not db" -q
python -m pytest backend\tests\test_api_health.py -v
```

Seen for the first: `245 passed, 1439 deselected, 1 warning in 39.27s`. These are the tests that need no database; they also run while Docker is stopped, and they include "the API starts while the database is down". Seen for the second: one line per test, for example `backend\tests\test_api_health.py::test_health_answers_while_the_database_is_down PASSED`, ending with `16 passed, 1 warning in 8.43s`.

The whole run takes two to three minutes. Much of that is deliberate: every registration and every login in a test computes a real Argon2id hash.

### Step 12. Check the code style

```powershell
ruff check backend
ruff format --check backend
```

Seen:

```text
All checks passed!
82 files already formatted
```

### Step 13. Record the result

1. Update `DEVELOPMENT_STATUS.md` with what you saw yourself: the start lines of step 3, the result of step 6, the last line of step 11.
2. Tick the checklist in section 10 only for rows whose output you saw yourself.
3. Commit. (Not run here: on 15 November 2026 the project folder was not yet a Git repository; that is still an open item of Phase 1.) Before `git add`, read `git status --short`: `.env` must not be in the list.

## 8. How the tests are organised

All tests are in `backend\tests` and run with one command. The rules of Phase 2 still hold: the tests use `causeway_traffic_test` only, a database test is skipped (not passed) when PostgreSQL cannot be reached, and what a test writes is rolled back.

What is new in Phase 3:

- **`api_fixtures.py`** holds the fixtures of the API tests. The fixture `client` is a FastAPI `TestClient` whose requests use the test's own database connection, with a new session for every request, exactly as in production. What a request commits is visible to the test; everything is rolled back after the test. No server is started and no network port is used.
- **The `db` mark** is set on each test that needs PostgreSQL. `-m "not db"` selects the 245 tests that do not.
- **Faults were put in on purpose.** After the suite was green, single rules were broken in the code one at a time (reuse detection off, a revocation not committed, a token written to the log, and so on) to see whether a test notices. Where none did, a test was added. The numbers are in `DEVELOPMENT_STATUS.md`, section 2.
- **No test waits for time to pass.** An expired token is built with times in the past.
- **A failing test must not print a secret.** Tokens and hashes are compared outside the `assert`, and `assert_status()` never prints a response body.

The table says what each file is there to prove. The comment at the top of each file is the authority. The counts are the tests collected on 15 November 2026 (a parametrised test counts once per case).

| File | Tests | What it is there to prove |
|---|---|---|
| `test_api_app.py` | 33 | The application as a whole: exactly the 15 endpoints under the four groups, the documentation pages answer, the Authorize button exists, CORS allows only the listed origins, and a test request really runs on the test database |
| `test_api_startup.py` | 40 | What happens at start: the guard stops every mismatch of mode and database, also from the URL alone while PostgreSQL is down; the clean-up really commits; the API starts while the database is down; a connection attempt gives up within seconds; the start line shows the database name and never a password; the log format |
| `test_api_health.py` | 16 | `GET /health` answers without a database; `GET /health/database` measures its latency and is a 503 that names nothing when the database is down |
| `test_api_errors.py` | 52 | The one error shape for every kind of error, and that neither an answer nor a log line contains a stack trace, SQL, a refused value or a secret |
| `test_api_request_limits.py` | 17 | A body over 16 KiB is a 413 on every endpoint that takes a body; a 422 lists at most 20 problems; the waiting line; `GET /health` never waits; a late error is logged by class name only |
| `test_api_security.py` | 61 | `security.py` on its own: Argon2id hashes, the dummy verification, at most two hashes at once, HS256 with exactly `sub`, `iat`, `exp`, every kind of token that must be refused, the refresh-token value and its SHA-256 hash, the e-mail check, the start-up check of the secret |
| `test_api_deps.py` | 32 | `deps.py`: no header, a bad header, an expired token; the users row is read in every request; the role comes from the row and a role claimed in a token is ignored; guests and roles are refused where a route requires more |
| `test_api_auth_access_token.py` | 46 | The same token rules on the real endpoints: each refused token is wrong in exactly one way |
| `test_api_auth_guest.py` | 11 | `POST /auth/guest`: a new row without credentials each time, and a guest is the same user after the access token has expired |
| `test_api_auth_register.py` | 63 | Registration: one row with a hash and the address in lower case; the two 409 answers; the 422 never repeats the refused value; the guest upgrade keeps the row and revokes the old tokens; the "lost race" branches |
| `test_api_auth_password_storage.py` | 21 | The roadmap's sentence "a hash, not a password": Argon2id with the library defaults, the password in no column of any row, hashed exactly once, never returned and never logged |
| `test_api_auth_login.py` | 38 | Login: a working pair in a new family; wrong password and unknown e-mail give the same 401 with the same work; odd addresses never reach the database; an inactive account is refused |
| `test_api_auth_me.py` | 13 | `GET /auth/me`: exactly the seven fields, taken from the row in every request |
| `test_api_auth_refresh.py` | 43 | Rotation, reuse detection, the lost-response retry, expiry first, the revocation committed before the 401, one error for every failure, deactivation |
| `test_api_auth_logout.py` | 20 | Logout: revokes one family, always 204, other devices stay signed in, the access token issued before still works until it expires |
| `test_api_auth_locking.py` | 10 | The row lock: the statement text, that it really blocks a second connection, that the service locks before it reads the token, and that a second refresh of the same token waits |
| `test_api_auth_storage.py` | 9 | What is left behind: only hashes in the tables, no secret and no e-mail address in the log, reuse and retry always leave a log line, `repr()` hides passwords and tokens |
| `test_api_auth_cleanup.py` | 10 | The start-up clean-up: only expired rows go, nothing depends on it, a failure never stops the API |
| `test_api_users_profile.py` | 69 | The profile; who is let in on all six `/users` endpoints; one user's `PUT` never changes another user's row |
| `test_api_users_preferences.py` | 59 | Preferences: defaults without a row, the upsert sets `updated_at`, the checkpoint is named by its code, bad values are a 422 and write nothing |
| `test_api_users_notification_settings.py` | 59 | Notification settings: defaults, upsert, strict booleans and minutes, `push_token` is never accepted |
| `test_api_traffic_checkpoints.py` | 18 | The checkpoint list equals the `locations` table row by row; the two facts the app's honesty labels depend on |

That is 740 tests. With the eleven Phase 2 files (944 tests) the suite has 1684.

Things the automated tests do not show, and where they are done by hand: a real server process on a real port (steps 3 to 7), Swagger UI in a browser (steps 5 and 6), and stopping the database container (step 9).

## 9. Common errors and fixes

Messages in quotation marks were seen on this PC on 15 November 2026 unless the row says otherwise.

| Symptom | Cause | Fix |
|---|---|---|
| `.\.venv\Scripts\Activate.ps1 : File ...\Activate.ps1 cannot be loaded because running scripts is disabled on this system.` | The PowerShell execution policy is `Restricted`, so activation is blocked. (Seen by starting a PowerShell with that policy; this PC's own policy for the user is `RemoteSigned`, shown by `Get-ExecutionPolicy -List`) | Set `RemoteSigned` for your account once, as `setup_windows.md` section 5.3 describes. Or skip activation and call the tools by path: `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`, which is how the servers of this guide were started |
| `The term '.\.venv\Scripts\Activate.ps1' is not recognized ...`, or pytest prints `ERROR: file or directory not found: backend\tests` and `no tests ran` | Wrong folder: PowerShell is not in the project root | `cd` to the folder that contains `docker-compose.yml`. (`python -m uvicorn app.main:app` itself works from any folder once `.venv` is active, because the package is installed; the relative paths `.\.venv`, `backend\tests` and `--reload-dir backend` do not) |
| `ERROR:    Error loading ASGI app. Could not import module "main".` | The module name is wrong (seen with `uvicorn main:app`) | The name is `app.main:app`. If the message names `app` instead, the editable install is missing: Phase 2 guide, step 1 (not reproduced here) |
| The API takes about five seconds longer to start and logs `WARNING app.main the database could not be reached at start-up (OperationalError sqlstate=None) ...`; `GET /health/database` and every endpoint that uses the database answer 503 `database_unavailable` | PostgreSQL does not answer: Docker Desktop's engine is not running, or the `db` container is stopped. (Seen with a database address on which nothing listens; Docker itself was not stopped here, and the message `docker compose ps` prints without an engine was not reproduced) | Start Docker Desktop, wait for its engine, `docker compose up -d db`, repeat `docker compose ps` until `healthy`. Then restart the API, so that the guard and the clean-up run |
| Requests are slow by about two seconds each, or (database) every connection takes about two minutes | The name `localhost`. The API listens on `127.0.0.1` only; Windows tries another address for `localhost` first. Measured on this PC for the API: 2.09 s through `http://localhost:8012`, 0.03 s through `http://127.0.0.1:8012`. Measured in Phase 2 for the database URLs: about 130 s through `localhost` | Write `127.0.0.1` everywhere: in the browser, in PowerShell, and in the three database URLs of `.env` |
| `ERROR:    [Errno 10048] error while attempting to bind on address ('127.0.0.1', 8012): ... only one usage of each socket address ... is normally permitted`, and the server exits | The port is already in use, usually by an API you started earlier in another window. Note that the start-up tasks had already run before this message | Find the owner: `Get-NetTCPConnection -LocalPort 8000 -State Listen`, then `Get-Process -Id <OwningProcess>`. Stop that server, or start this one with another `--port` |
| Every padlocked call answers 401 `{"error":{"code":"token_expired","message":"The access token has expired.","details":[]}}` | The access token lives 30 minutes. (Seen with a token built with a time in the past; nobody waited 30 minutes) | `POST /auth/refresh` with your latest refresh token, or `POST /auth/login`; in Swagger, Authorize again with the new access token |
| 401 `not_authenticated` ("Sign in is required.") | The request had no `Authorization` header: Swagger is not authorized, or `-Headers` was forgotten | Step 6, point 2 |
| 401 `invalid_token` ("The access token is not valid.") | The text sent is not a token of this API (seen with `Bearer not-a-token`). Typical: quotation marks copied with the token, a cut-off end, or the word `Bearer` pasted into Swagger's dialog, which adds it itself | Copy exactly the value of `access_token` |
| 401 `invalid_refresh_token` although the token "was just working" | The token was already exchanged and a newer one was used (reuse: the whole family is revoked), or the guest it belonged to registered, or it was logged out | Always keep only the newest pair. If the family is revoked: log in again, or `POST /auth/guest` for a new guest |
| A 422 with a list under `details` | The body does not fit the schema. Each item says where (`loc`), what (`msg`) and which rule (`type`); the refused value itself is never repeated. Seen, for an invalid address, a short password and an unknown key in one request: `{"loc":["body","email"],"msg":"Value error, not a valid e-mail address","type":"value_error"}`, `{"loc":["body","password"],"msg":"String should have at least 8 characters","type":"string_too_short"}`, `{"loc":["body","nickname"],"msg":"Extra inputs are not permitted","type":"extra_forbidden"}`. For broken JSON: `{"loc":["body",20],"msg":"JSON decode error","type":"json_invalid"}`. For a checkpoint code that does not exist: `{"loc":["body","preferred_checkpoint_code"],"msg":"Unknown checkpoint code.","type":"unknown_checkpoint"}` | Correct the field named in `loc`. In Swagger, replace the example values (`"string"`) with real ones. A `PUT` needs every key |
| 409 `already_registered` in Swagger | Swagger is authorized with the token of a registered user (not reproduced by hand; `test_register_with_the_bearer_of_a_registered_user_is_refused`) | Authorize, Logout, then register |
| 413 `payload_too_large` ("The request body is too large.") | The body is larger than 16 KiB (seen with a 20 000-character address) | No body of this phase needs more than 1 KiB; check what is being sent |
| `app.database.guard.DatabaseModeError: APP_ENV=development, but the connection is to the test database 'causeway_traffic_test'. ...` followed by `ERROR:    Application startup failed. Exiting.` (exit code 3) | The guard found that the mode and the database do not fit. (Seen by starting in development mode with a database URL that names the test database on a closed port, so no real database was reached) | Compare the database name at the end of each URL in `.env` with `.env.example`. Look for a leftover variable with `Get-ChildItem Env:APP_ENV` and remove it with `Remove-Item Env:APP_ENV`. Do not weaken the guard |
| `WARNING app.core.security JWT_SECRET_KEY is still the placeholder of .env.example. ...` at start | The settings resolve to the placeholder secret: the `JWT_SECRET_KEY` line of `.env` was not replaced, or is missing. On 15 November 2026 this was the case on this PC | Generate a secret with the command in `.env.example`, paste it into `.env`, restart. Do this before a phone can reach the API |
| Accounts created yesterday are gone | The API was running with `APP_ENV=test`, and the tests have run since: they empty the test database | Use the development database for accounts you want to keep |
| The server restarts while you edit a document | `--reload` without `--reload-dir backend` watches the whole project folder | Step 3 |
| The window was closed but the port is still in use | The server process is still running | `Get-NetTCPConnection -LocalPort 8000 -State Listen`, then `taskkill /PID <OwningProcess> /T /F` (`/T` also ends the helper processes; this is how the servers of this guide were stopped) |
| A login takes 0.1 to 0.2 seconds | Argon2id is slow on purpose | Nothing to fix |
| A long `ValidationError` for `Settings`, database tests skipped, `password authentication failed` | Configuration and database problems | Phase 2 guide, section 7 |

If an error is not in this table: copy the complete message (check that it contains no token and no URL), note the command and the step, and do not change code until you know which layer of section 4 is wrong.

## 10. Phase 3 exit checklist

The items are copied from `roadmap.md` (Phase 3). "Evidence" names a test or a command of this guide. "State" is what could honestly be said on 15 November 2026. The boxes in `roadmap.md` are still unticked, as they are for Phases 1 and 2: tick a row after you have seen its output yourself.

| # | Item (from `roadmap.md`) | Evidence | State |
|---|---|---|---|
| 1 | `uvicorn app.main:app` starts and `/docs` lists the routers | Steps 3 and 5. `test_api_app.py::test_openapi_lists_exactly_the_fifteen_endpoints`, `::test_openapi_groups_the_endpoints_under_the_four_router_tags`, `::test_documentation_pages_answer` | Proven in test mode on port 8012, and once against the development database on port 8000 (read-only requests, `/docs` answered 200; step 3) |
| 2 | Passwords stored only as Argon2id hashes (pwdlib); access tokens are HS256 JWTs (PyJWT); the secret comes from `.env`. Refresh tokens are random values, stored only as SHA-256 hashes | Step 8. `test_api_auth_password_storage.py::test_the_stored_hash_is_argon2id_with_the_library_defaults`, `::test_the_password_is_in_no_column_of_any_row`; `test_api_security.py::test_access_token_is_hs256_with_exactly_the_claims_sub_iat_exp`, `::test_access_token_cannot_be_checked_with_another_secret`, `::test_generate_refresh_token_gives_43_url_safe_characters`, `::test_hash_refresh_token_is_the_sha256_hex_digest`; `test_api_auth_storage.py::test_the_tables_hold_only_hashes` | Proven. Open task: on this PC the settings still resolve to the placeholder secret (the API said so in its start-up warning; `.env` itself was not opened); replace it in `.env` |
| 3 | The settings module refuses to start with a placeholder secret when `APP_ENV` is `production` (accepted in `development` and `test`) | `test_config.py::test_placeholder_secret_is_refused_in_production`, `::test_placeholder_secret_is_accepted_outside_production` (Phase 2); `test_api_security.py::test_a_short_secret_stops_the_api_in_production`; `test_api_startup.py::test_api_does_not_start_in_production_with_a_short_secret` | Proven by tests. A real `uvicorn` start with `APP_ENV=production` was not tried |
| 4 | Session renewal works as designed: `/auth/refresh` and `/auth/logout` pass their tests, and no raw refresh token or access token is stored or written to a log | `test_api_auth_refresh.py` (43), `test_api_auth_logout.py` (20), `test_api_auth_locking.py` (10); `test_api_auth_storage.py::test_the_tables_hold_only_hashes`, `::test_nothing_secret_is_logged`. Steps 6 to 8, and the search of the server log in section 5.5 | Proven |
| 5 | Role and guest status are read from the `users` row on every request, never from the token | `test_api_deps.py::test_the_role_comes_from_the_row_not_from_the_token`, `::test_role_and_guest_claims_in_a_token_are_ignored`, `::test_the_user_row_is_loaded_in_every_request` | Proven |
| 6 | Expired refresh tokens are deleted at API start, and the API still starts when the database is down | `test_api_startup.py::test_purge_really_deletes_the_expired_rows_and_only_those`, `::test_startup_runs_the_purge_after_the_guard`, `::test_api_starts_and_health_answers_while_the_database_is_down`; `test_api_auth_cleanup.py`. Step 9 | Proven by tests and by a real start with an unreachable database address. In the real starts the clean-up found 0 rows to delete; a deletion of expired rows was seen in the tests only. Stopping the container by hand was not done |
| 7 | The database-mode guard stops the API and the migrations when the mode and the connected database do not match | API: `test_api_startup.py::test_api_does_not_start_on_the_wrong_database`, `::test_guard_stops_every_mode_that_does_not_match_the_connected_database`, `::test_guard_stops_a_url_that_names_the_wrong_database_while_postgresql_is_down`, and the refused start of section 9 (exit code 3). Migrations: `backend\alembic\env.py` calls the same guard; the guard function is tested in `test_db_connection.py::test_guard_refuses_a_database_that_does_not_match_the_mode` and `::test_guard_refuses_the_test_connection_in_any_other_mode` | API: proven. Migrations: the guard and its call are in place, the guard function is tested, and its line `Database 'causeway_traffic' matches the mode 'real'` was seen in the Phase 2 run of Alembic. A **refused** `alembic` run itself was not performed (the workflow that built this phase may not run Alembic), so that half of the row rests on the tested function, not on an observed refusal |
| 8 | A guest account can later register and keep the same `users` row | `test_api_auth_register.py::test_guest_upgrade_keeps_the_row_and_revokes_the_old_tokens`. Step 6, point 5, and step 7 (same id before and after) | Proven |
| 9 | The limits of guest accounts are written down for the app and the report | Section 5.4 of this guide; `README.md`, "Limits of guest accounts and of sessions" | Written down. They still have to be carried into the app's texts (Phase 9) and into the report |
| 10 | Decide whether `{checkpoint_id}` in paths is the numeric `locations.id` or the checkpoint code, and record it in `README.md` | Section 11; `README.md`, "Decision: what `{checkpoint_id}` means" | Recorded as a **proposed** decision (the code). It awaits the project owner's confirmation |
| 11 | Tests run against `causeway_traffic_test`, never the development database | `conftest.py` (Phase 2: stops the run for any other name); `test_api_app.py::test_a_request_runs_on_the_test_database`. The start lines of every server run in this guide name `causeway_traffic_test` | Proven |
| 12 | `ruff` reports no errors | Step 12 | Proven: `All checks passed!` and `82 files already formatted` |

The roadmap's expected outputs for this phase:

| Expected output | State |
|---|---|
| All Phase 3 tests pass | Step 11 |
| `GET /api/v1/health/database` returns success with the container up and a clear failure with it stopped | Success: seen (step 4). Failure: seen with an unreachable database address (step 9); not yet with the container itself stopped |
| A registered user appears in `users` with a hash, not a password | Seen (step 8) |
| Manual check through Swagger UI at `/docs` and through Bruno or Postman | Swagger UI: done once in test mode (steps 5 and 6). Bruno or Postman: not used; PowerShell was used instead (step 7) |

When every row is ticked or written up in `DEVELOPMENT_STATUS.md`, Phase 3 is finished and Phase 4 (the worker and the external data sources) can start. Phase 4 uses the settings, the logging rules, the sessions and the guard of this phase.

## 11. The decision on `{checkpoint_id}`

**In every API path `{checkpoint_id}` is the checkpoint code** (`WOODLANDS`, `TUAS`, `JB_CIQ`, `SECOND_LINK`), not the numeric `locations.id`. This is a proposed decision; it is recorded in `README.md` as the roadmap requires and awaits the owner's confirmation.

Why the code and not the number:

1. The four codes are fixed names of the project (`architecture.md`, section 5.1). The number is a storage detail written by `seed.sql`.
2. `/api/v1/traffic/WOODLANDS/images` explains itself in a log, in Swagger and in the report. `/api/v1/traffic/1/images` does not.
3. The app can keep the four codes as constants and never has to translate a number.

What follows from it:

- Request bodies name a checkpoint by its code too. Phase 3 has one such field, `preferred_checkpoint_code` in `PUT /users/preferences`. A code that does not exist is a 422 of type `unknown_checkpoint` (seen, section 9).
- No path of Phase 3 has a `{checkpoint_id}` yet. The first ones come in Phase 4, where an unknown code in a path will be a 404.
- The numeric id is returned by `GET /traffic/checkpoints` for information (it is what you see in pgAdmin as `location_id`). It is never accepted as input.

## 12. What awaits the owner's confirmation

Work proceeded on each of these. The complete lists, with the reasons, are in `DEVELOPMENT_STATUS.md`, section 6 ("Phase 3: for the project owner to confirm"). The ones that change what a user of the API sees:

| Point | What was built |
|---|---|
| Endpoints outside the brief's list | `POST /auth/guest`, `/auth/refresh`, `/auth/logout` and the `notification-settings` pair (already on the confirmation list of `architecture.md`, rows 16, 20 and 22), and **`GET /users/preferences`**, added in this phase so that stored onboarding answers can be read back |
| `{checkpoint_id}` | The checkpoint code (section 11) |
| Login format | `POST /auth/login` takes JSON like every other endpoint. There is no OAuth2 password form; Swagger's Authorize takes a pasted access token, which also works for a guest |
| `account_inactive` | A 401, not a 403, so that the app's rule "on a 401, refresh once, then sign out" also ends a deactivated session |
| Request-body limit | 16 KiB, answered with 413 `payload_too_large`. The plan had left a size limit to the hosting set-up of Phase 12; a review showed that one large request could freeze the API without it |
| Waiting line | At most 15 requests inside the application at once (the size of the connection pool); the rest wait. At most 20 problems are listed in a 422 |
| Connect timeout | A database connection attempt gives up after 5 seconds. It is added by the API's start-up; the engine in `backend\app\database\session.py` (a Phase 2 file) was not changed, so the worker of Phase 4 will need the same decision |
| Guest upgrade and deactivation | The upgrade statement also requires `is_active`. `database_design.md` section 12.3 still shows it without that condition |
| Placeholder secret | In development the API warns at start while the placeholder is in use. Replacing it in `.env` is a manual step |
| Two proposals that were **not** built | A cap on the number of times the last-used refresh token may be exchanged, and a clean-up that keeps the evidence of reuse after `REFRESH_TOKEN_EXPIRE_DAYS` is lowered. Both would change the settled session-renewal design |

Also still open, for a later phase: none of the limits (16 KiB, 15 requests, two hashes of 64 MiB, 5 seconds) was measured on the hosting tier, and there is no rate limiting. Both belong to Phase 12.

## 13. Commands you will keep using

| Task | Command (project root, `.venv` active) |
|---|---|
| Start the database | `docker compose up -d db` |
| Start the API (development database) | `python -m uvicorn app.main:app --host 127.0.0.1 --port 8000` |
| Start the API with reload while editing code | `python -m uvicorn app.main:app --reload --reload-dir backend --host 127.0.0.1 --port 8000` |
| Try the API on the test database | `$env:APP_ENV = 'test'`, then the start command; afterwards `Remove-Item Env:APP_ENV` |
| Open the documentation page | `http://127.0.0.1:8000/docs` |
| Is the API running? | `Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/health` |
| Does the database answer? | `Invoke-RestMethod -Uri http://127.0.0.1:8000/api/v1/health/database` |
| Stop the API | `Ctrl+C` in its window |
| Who uses port 8000? | `Get-NetTCPConnection -LocalPort 8000 -State Listen` |
| Run all tests | `python -m pytest backend\tests -q` |
| Run the tests that need no database | `python -m pytest backend\tests -m "not db" -q` |
| Check the code style | `ruff check backend` and `ruff format --check backend` |

A new endpoint in a later phase follows the same path as the login of section 4: a schema for its body, a repository function for each statement, a service function that decides and commits, a router function that calls it, and tests for every answer it can give.
