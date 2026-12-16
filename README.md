# MacroTrack

**MacroTrack** is a RESTful API for nutrition and macronutrient tracking, built with Python and FastAPI.

The project is designed to help users monitor their daily calorie intake and macronutrients: protein, fat, and
carbohydrates.

MacroTrack is currently under active development. The API includes a product catalog with nutritional values per
100 grams, user registration, token-based authentication, Redis-backed login rate limiting, and a personal food
diary with automatic nutritional calculations and totals for a selected time period, personal daily nutrition goals,
and timezone-aware daily progress tracking.

The project also serves as a practical backend development portfolio project, focusing on API design, relational
databases, database migrations, automated testing, and continuous integration.

## Tech Stack

| Technology     | Purpose                                       |
|----------------|-----------------------------------------------|
| Python 3.14    | Main programming language                     |
| FastAPI        | REST API framework                            |
| Pydantic       | Request validation and response serialization |
| pydantic-settings | Typed application configuration              |
| SQLAlchemy     | Object-relational mapping (ORM)               |
| PostgreSQL 18  | Relational database                           |
| Alembic        | Database schema migrations                    |
| Docker Compose | PostgreSQL and Redis container management     |
| Redis 8        | Login rate limiting                           |
| uv             | Dependency and Python environment management  |
| pytest         | Automated testing                             |
| Ruff           | Code linting                                  |
| mypy           | Static type checking                          |
| GitHub Actions | Continuous integration                        |
| pwdlib / Argon2 | Password hashing                              |

## Features

### Implemented

**Product Catalog**

- Create products with nutritional information.
- Retrieve products with bounded pagination, stable sorting, and name search.
- Retrieve an individual product by ID.
- Partially update an existing product.
- Delete products.
- Store nutritional values per 100 grams.
- Support an optional product brand.
- Normalize product names and enforce case-insensitive uniqueness in PostgreSQL.
- Validate nutritional values and product identifiers.

**User Registration**

- Register users through `POST /users` without an administrator API key.
- Validate usernames (3–30 ASCII letters, digits, or underscores) and passwords (8–128 characters).
- Enforce case-insensitive username uniqueness while preserving the submitted capitalization.
- Hash passwords with Argon2 through `pwdlib`; store only the password hash.
- Return only user `id` and `username`, never passwords or password hashes.
- Respond with `201 Created` on success, `409 Conflict` for a taken username, and `422` for invalid input.

**Administrator Authorization**

- Protect product creation, modification, and deletion.
- Authenticate administrative requests using an API key and HTTP Bearer authentication.
- Allow public read-only access to the product catalog.

**Food Diary**

- Create, retrieve, partially update, and delete personal food entries.
- Record a product, portion weight in grams, and timezone-aware consumption time.
- Restrict all diary operations to the authenticated user's own entries.
- Calculate calories, protein, fat, and carbohydrates from current product values using SQL joins.
- Aggregate nutritional totals for a selected time period in PostgreSQL.
- Paginate diary entries with bounded `limit` and `offset` parameters.
- Prevent deletion of products referenced by food entries.

**Nutrition Goals and Progress**

- Create, retrieve, replace, and delete one daily nutrition goal per user.
- Atomically create or replace goals using PostgreSQL UPSERT.
- Calculate daily progress for calories, protein, fat, and carbohydrates.
- Support calendar days in named IANA time zones, including daylight saving transitions.
- Report consumed amounts, remaining amounts, and completion percentages.

**Authentication and Security**

- Short-lived JWT access tokens and rotating refresh tokens in HttpOnly cookies.
- SHA-256 hashes of refresh tokens in PostgreSQL; CSRF protection for authentication requests.
- Redis-backed login rate limiting: five attempts per IP per 60-second fixed window by default.
- Centralized validation error handling without raw input or exception context.
- No-store caching policy for successful diary and nutrition goal responses and handled validation errors.

**Database Management**

- PostgreSQL persistence using SQLAlchemy.
- Database schema versioning with Alembic.
- Database initialization through migrations.

**Code Quality and Testing**

- Automated tests with pytest and FastAPI TestClient.
- A separate PostgreSQL database for testing with per-test transaction rollback and SQLAlchemy savepoints.
- Tests for registration service logic, HTTP responses, password hashing, and schema validation.
- Ruff linting and strict mypy checks.
- PostgreSQL integration tests covering diary ownership, aggregation, pagination, and concurrent updates.
- GitHub Actions CI for Pull Requests targeting `main`.

### Planned

- Refresh-token family management and absolute session expiry.
- Optional meal grouping and additional portion units.
- Weekly and monthly nutritional progress tracking.
- Historical nutrition goals.
- Product submission requests with administrator review.

These features are planned and are not part of the current API.

## Project Structure

```text
macrotrack/
├── .github/workflows/ci.yml
├── docs/security-review.md
├── migrations/
├── src/macrotrack/
│   ├── models/           # SQLAlchemy models
│   ├── schemas/          # Pydantic request and response schemas
│   ├── services/         # Business logic and SQL queries
│   ├── routers/
│   │   ├── auth.py
│   │   ├── food_entries.py
│   │   ├── health.py
│   │   ├── nutrition_goals.py
│   │   ├── products.py
│   │   └── users.py
│   ├── auth.py
│   ├── config.py          # Centralized application configuration
│   ├── database.py
│   ├── dependencies.py   # Shared FastAPI dependencies
│   ├── main.py            # Application assembly and exception handlers
│   ├── redis_client.py
│   ├── security.py
│   └── tokens.py
├── tests/
├── .env.example
├── alembic.ini
├── compose.yaml
├── pyproject.toml
├── README.md
└── uv.lock
```

## Getting Started

### Prerequisites

Make sure the following tools are installed:

- Git
- Python 3.14 (or uv to install it)
- [uv](https://docs.astral.sh/uv/)
- Docker with Docker Compose

### 1. Clone the repository

```bash
git clone https://github.com/VTuhashvili98-lab/macrotrack.git
cd macrotrack
```

### 2. Install Python and dependencies

Install the required Python version:

```bash
uv python install 3.14
```

Synchronize the project environment:

```bash
uv sync --locked
```

This creates the project's virtual environment and installs dependencies according to the existing lockfile.

### 3. Configure environment variables

Copy the example configuration to a local `.env` file:

```bash
cp .env.example .env
```

Replace the example credentials and keys with your own local values. Generate two independent strong secrets
(for example, run `openssl rand -hex 32` once for each secret).

All deployment settings are defined and validated in `src/macrotrack/config.py` using pydantic-settings.
Settings are grouped into database, Redis, and authentication configuration. Environment variables override
values from the project-root `.env` file; unspecified optional settings use the defaults below.
Run the application and migrations from the project root, and restart the application after changing configuration.
The API rejects missing required settings, blank secrets, invalid ports, timeouts and authentication limits at startup.
Alembic only requires the database settings.

| Environment variable | Default | Purpose |
|---|---|---|
| `POSTGRES_USER` | Required | PostgreSQL username |
| `POSTGRES_PASSWORD` | Required | PostgreSQL password |
| `POSTGRES_DB` | Required | PostgreSQL database |
| `POSTGRES_HOST` | `127.0.0.1` | PostgreSQL host |
| `POSTGRES_PORT` | `5432` | PostgreSQL port (1–65535) |
| `REDIS_HOST` | `127.0.0.1` | Redis host |
| `REDIS_PORT` | `6379` | Redis port (1–65535) |
| `REDIS_CONNECT_TIMEOUT` | `1.0` | Positive connection timeout in seconds |
| `REDIS_SOCKET_TIMEOUT` | `1.0` | Positive socket timeout in seconds |
| `JWT_SECRET_KEY` | Required | JWT signing secret |
| `ADMIN_API_KEY` | Required | Administrator bearer key |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | Access token lifetime (1–525600 minutes) |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `30` | Refresh token and cookie lifetime (1–3650 days) |
| `REFRESH_COOKIE_SECURE` | `true` | Secure cookie flag (true or false) |
| `LOGIN_RATE_LIMIT` | `5` | Allowed login attempts (positive 32-bit integer) |
| `LOGIN_RATE_WINDOW_SECONDS` | `60` | Fixed rate-limit window in seconds (positive 32-bit integer) |

Fixed API and security policies remain non-configurable, including pagination bounds, the HS256 signing
algorithm and the refresh cookie's HttpOnly, SameSite and path attributes. Redis uses no automatic retries
and database 0, while the integration tests use Redis database 15 and PostgreSQL database `macrotrack_test`.

The `.env` file is excluded from version control and must not be committed to Git.

### 4. Start PostgreSQL and Redis

Start both service containers:

```bash
docker compose up -d
```

By default, the database listens on:

```text
127.0.0.1:5432
```

The Docker Compose configuration uses PostgreSQL 18 with a persistent Docker volume and Redis 8 on
`127.0.0.1:6379`. Redis stores temporary rate-limit counters and has persistence disabled. Set the corresponding port variables to change the host-side port mappings.

### 5. Apply database migrations

Create the database schema using Alembic:

```bash
uv run --env-file .env alembic upgrade head
```

This applies the available migrations to the database specified by `POSTGRES_DB`.

### 6. Start the API

Run the FastAPI application:

```bash
uv run --env-file .env uvicorn macrotrack.main:app --reload
```

The API will be available at:

http://127.0.0.1:8000

Interactive API documentation:

- Swagger UI: http://127.0.0.1:8000/docs
- ReDoc: http://127.0.0.1:8000/redoc

The `--reload` option is intended for local development.

## API Endpoints

### Health Check

| Method | Endpoint  | Description                         |
|--------|-----------|-------------------------------------|
| GET    | `/health` | Check API and database connectivity |

Successful response:

```json
{
  "status": "ok"
}
```

### Product Catalog

| Method | Endpoint                 | Description              | Access |
|--------|--------------------------|--------------------------|--------|
| GET    | `/products`              | List/search products     | Public |
| GET    | `/products/{product_id}` | Retrieve a product by ID | Public |
| POST   | `/products`              | Create a product         | Admin  |
| PATCH  | `/products/{product_id}` | Update a product         | Admin  |
| DELETE | `/products/{product_id}` | Delete a product         | Admin  |

### Product Data

Each product contains the following fields:

| Field      | Type           | Description                      |
|------------|----------------|----------------------------------|
| `id`       | Integer        | Unique product identifier        |
| `name`     | String         | Case-insensitive unique name     |
| `brand`    | String or null | Optional brand                   |
| `calories` | Decimal        | Kilocalories per 100 g           |
| `protein`  | Decimal        | Protein in grams per 100 g       |
| `fat`      | Decimal        | Fat in grams per 100 g           |
| `carbs`    | Decimal        | Carbohydrates in grams per 100 g |

All nutritional values must be non-negative, at most 999999.99, and have at most two decimal places.
POST and PATCH reject unknown fields. Product names are normalized by trimming and collapsing whitespace,
while preserving capitalization. Blank names and NUL characters in names, brands, and search are rejected. PATCH permits explicit null only for brand.
Duplicate names (regardless of case) and deletion of referenced products return 409 Conflict.

### Example: Create a Product

**Request**

```http
POST /products
Authorization: Bearer YOUR_ADMIN_API_KEY
Content-Type: application/json
```

**JSON body**

```json
{
  "name": "Oatmeal",
  "brand": "Example Brand",
  "calories": 370,
  "protein": 13.0,
  "fat": 7.0,
  "carbs": 60.0
}
```

The API validates the request and stores the product in PostgreSQL.

A successful creation returns HTTP `201 Created` and the created product.

### Example: Retrieve Products

**Request**

```http
GET /products?search=oat&limit=20&offset=0
```

| Parameter | Description |
|---|---|
| `search` | Optional case-insensitive literal substring of the name, 1–200 characters, not blank |
| `limit` | Page size, 1–100; default 100 |
| `offset` | Matching rows to skip, 0–2147483647; default 0 |

Results are sorted by lower(name), then id, and returned as a JSON array. Search precedes pagination.
Percent, underscore, and slash in search are literal characters, not SQL wildcards. Offset pagination can shift
when products change between requests. Invalid query parameters return 422.

The product-name migration processes existing names in bounded batches, updating only changed names, and aborts transactionally if blank names or
case-insensitive duplicates exist. Resolve those conflicts manually before retrying; no products are deleted.
Downgrading restores the old uniqueness constraint but does not restore original whitespace.

**Example response**

```json
[
  {
    "id": 1,
    "name": "Oatmeal",
    "brand": "Example Brand",
    "calories": "370.00",
    "protein": "13.00",
    "fat": "7.00",
    "carbs": "60.00"
  }
]
```

The example represents possible response data. Actual results depend on the contents of the database.

### User Registration

| Method | Endpoint | Description | Access |
|--------|----------|-------------|--------|
| POST   | `/users` | Register a new user | Public |

**Request**

```http
POST /users
Content-Type: application/json
```

```json
{
  "username": "Alex123",
  "password": "example-password-123"
}
```

**Successful response — `201 Created`**

```json
{
  "id": 1,
  "username": "Alex123"
}
```

The response contains only `id` and `username`. The password is hashed using Argon2 before it is stored in
PostgreSQL, and neither the original password nor `password_hash` is returned.

**Validation and error responses**

- `username`: 3–30 characters, limited to ASCII letters (`A-Z`, `a-z`), numbers (`0-9`), and `_`.
- `password`: 8–128 characters.
- Usernames are unique case-insensitively: `Alex123` and `alex123` cannot both be registered.
- `409 Conflict`: the username is already taken; response body is `{"detail": "Username already taken"}`.
- `422 Unprocessable Content`: invalid request data, with validation details returned by FastAPI.

Registration creates an account but does **not** log the user in or issue access/refresh tokens.

## Authentication

Product creation, updates, and deletion require an administrator API key.

Protected endpoints expect the following HTTP header:

```http
Authorization: Bearer YOUR_ADMIN_API_KEY
```

The API key is read from the `ADMIN_API_KEY` environment variable.

Requests without valid administrator credentials receive HTTP `401 Unauthorized`.

Only product catalog reads and the health check are public GET endpoints. The user profile and all food diary
endpoints, including nutrition goals and progress, require a valid user access token.

This is a separate administrator authentication mechanism for the current MVP.

### User authentication

| Method | Endpoint | Credentials |
|---|---|---|
| POST | `/auth/login` | JSON username/password and `X-CSRF-Protection: 1` |
| POST | `/auth/refresh` | Refresh cookie and `X-CSRF-Protection: 1` |
| POST | `/auth/logout` | Optional refresh cookie and `X-CSRF-Protection: 1` |
| GET | `/users/me` | `Authorization: Bearer ACCESS_TOKEN` |

Login and refresh return a JSON object with `access_token` and `token_type` only. The refresh token is delivered
through a host-only `Set-Cookie` header with `HttpOnly`, `Secure`, `SameSite=Lax`, `Path=/auth` and
a 30-day lifetime by default. The database stores only its SHA-256 hash. Each successful refresh revokes the old token and
issues a new one in a single transaction. By default, access tokens expire after 15 minutes; refresh expiry slides by 30 days
on each successful rotation. Responses containing tokens have `Cache-Control: no-store`.

The browser stores and attaches the cookie automatically. A frontend should keep the access token in memory,
send it in the Authorization header, and coordinate refresh calls so only one is in flight at a time. Refresh
requests have no JSON body. Login, refresh, and logout require the custom header `X-CSRF-Protection: 1` to prevent
simple cross-origin requests. This assumes a same-origin frontend, or a strict trusted-origin CORS allowlist if
cross-origin access is added later. Never enable credentialed CORS for untrusted origins. HttpOnly does not prevent
malicious same-origin scripts from making authenticated requests.

For production use HTTPS and keep `REFRESH_COOKIE_SECURE` at its secure default. Only for local HTTP development,
set `REFRESH_COOKIE_SECURE=false` in your local .env if your browser or HTTP client does not accept Secure cookies
over loopback HTTP. Automated integration tests use HTTPS URLs. Do not disable Secure in production.

Logout returns `204 No Content`, revokes the presented refresh token (if valid), and expires its cookie.
It is idempotent even if the cookie is missing or invalid. The frontend must clear its in-memory access token
and coordinate logout with in-flight refresh requests, including across tabs. If refresh wins a race with logout
using the old cookie, the successor token is not revoked by logout. Already-issued access tokens remain valid
until expiry (up to the configured access token lifetime, 15 minutes by default). See [security review](docs/security-review.md) for deployment limitations.

Absolute session expiry and refresh-token family reuse detection are not yet implemented.

## Food Diary API

All endpoints require the current user's access token:

```http
Authorization: Bearer ACCESS_TOKEN
```

| Method | Endpoint | Description |
|---|---|---|
| POST | `/food-entries` | Create an entry |
| GET | `/food-entries` | List entries in a time period, with pagination |
| GET | `/food-entries/summary` | Calculate total calories and macronutrients for a period |
| GET | `/food-entries/{entry_id}` | Retrieve an entry |
| PATCH | `/food-entries/{entry_id}` | Partially update an entry |
| DELETE | `/food-entries/{entry_id}` | Delete an entry |

### Create an entry

```http
POST /food-entries
Authorization: Bearer ACCESS_TOKEN
Content-Type: application/json
```

```json
{
  "product_id": 1,
  "grams": "250.00",
  "eaten_at": "2026-12-15T09:00:00+03:00"
}
```

Successful creation returns `201 Created` with the entry ID, product ID and name, portion weight, consumption
and creation timestamps, and calculated nutritional values. The portion must be positive, no greater than
999999.99 grams, and have at most two decimal places. The product must exist. The user ID is derived from
the access token, never accepted from the request body.

`eaten_at` must be an ISO 8601 datetime with an explicit UTC offset or `Z`. Numeric Unix timestamps,
naive datetimes and timestamps that cannot be represented in UTC (years 1–9999) are rejected with 422.
Timestamps are normalized to UTC before storage, and PostgreSQL connections use UTC.

PATCH accepts any subset of `product_id`, `grams`, and `eaten_at`; explicit nulls and extra fields are rejected.
Successful updates return `200 OK`, and successful deletion returns `204 No Content`.

### List entries and pagination

```http
GET /food-entries?start=2026-12-15T00:00:00%2B03:00&end=2026-12-16T00:00:00%2B03:00&limit=100&offset=0
```

| Parameter | Description |
|---|---|
| `start` | Required timezone-aware datetime, inclusive |
| `end` | Required timezone-aware datetime, exclusive |
| `limit` | Number of entries per page, 1–100; default 100 |
| `offset` | Number of matching entries to skip, 0–2147483647; default 0 |

The same timestamp validation applies to `start` and `end`. The service normalizes both period boundaries to UTC before querying. Clients specify the appropriate local-day boundaries
and URL-encode numeric timezone offsets when constructing query strings. The interval is half-open:
`start <= eaten_at < end`.

Entries are sorted by `eaten_at DESC, id DESC` and returned as a JSON array. Request subsequent pages by
increasing the offset by the page size. An empty page is returned as `[]`. Offset pagination may shift when
entries are added, edited, or deleted between requests; it does not provide a consistent multi-request snapshot.

### Nutritional summary

```http
GET /food-entries/summary?start=2026-12-15T00:00:00%2B03:00&end=2026-12-16T00:00:00%2B03:00
```

Example response:

```json
{
  "calories": "995",
  "protein": "80",
  "fat": "10.5",
  "carbs": "136.5"
}
```

The summary covers the entire requested period, independently of list pagination. SQLAlchemy builds a
PostgreSQL query using `JOIN`, `SUM`, and `COALESCE`. Empty periods return zero for all four totals. Decimal
values are serialized as strings; clients should not assume a fixed number of decimal places.

For each entry, nutrients are calculated as `product nutrient per 100 g * grams / 100`. The diary stores
the product reference and portion weight rather than nutritional snapshots. **Editing a product changes
historical diary calculations.** This is an intentional MVP trade-off. Products referenced by diary entries
cannot be deleted; attempting to do so returns `409 Conflict`.

### Errors

- `401 Unauthorized`: missing or invalid access token.
- `404 Not Found`: nonexistent product or nonexistent/inaccessible diary entry.
- `422 Unprocessable Content`: invalid request fields, period, or pagination.
- Validation errors return `detail` as a list for request validation or a string for an invalid period.
- Successful diary responses and handled diary validation and not-found errors include `Cache-Control: no-store`.

## Nutrition Goals and Progress API

All endpoints require `Authorization: Bearer ACCESS_TOKEN`. The user ID is derived from the access token.

| Method | Endpoint | Description | Success |
|---|---|---|---|
| GET | `/nutrition-goals` | Retrieve the current daily goal | 200 |
| PUT | `/nutrition-goals` | Create or fully replace the daily goal | 200 |
| DELETE | `/nutrition-goals` | Delete the current goal | 204 |
| GET | `/nutrition-goals/progress` | Calculate progress for a calendar day | 200 |

### Set a daily goal

```http
PUT /nutrition-goals
Authorization: Bearer ACCESS_TOKEN
Content-Type: application/json
```

```json
{
  "calories": "3200",
  "protein": "160",
  "fat": "90",
  "carbs": "437.5"
}
```

Calories are measured in kcal and macronutrients in grams per day. All four fields are required.
Calories must be positive; macronutrients may be zero. Each value must be at most 999999.99
with at most two decimal places. Unknown fields are rejected.

Each user has at most one goal, stored with the user ID as its primary key and foreign key.
PUT uses an atomic PostgreSQL UPSERT and returns the four targets plus timezone-aware
`created_at` and `updated_at` timestamps. GET returns the same response structure.
DELETE returns an empty response body.

### Daily progress

```http
GET /nutrition-goals/progress?day=2026-12-15&timezone_name=Europe/Moscow
Authorization: Bearer ACCESS_TOKEN
```

| Parameter | Description |
|---|---|
| `day` | Required calendar date (YYYY-MM-DD) |
| `timezone_name` | Required IANA time zone name, 1–255 characters |

Example response:

```json
{
  "start": "2026-12-15T00:00:00+03:00",
  "end": "2026-12-16T00:00:00+03:00",
  "calories": {"target": "3200", "consumed": "1600", "remaining": "1600", "percentage": "50"},
  "protein": {"target": "160", "consumed": "80", "remaining": "80", "percentage": "50"},
  "fat": {"target": "90", "consumed": "45", "remaining": "45", "percentage": "50"},
  "carbs": {"target": "437.5", "consumed": "218.75", "remaining": "218.75", "percentage": "50"}
}
```

The service accepts `day` only as a calendar date (not a Unix timestamp or datetime). It derives local calendar-day
boundaries using Python's `ZoneInfo`. The interval is half-open: `start <= eaten_at < end`. A day can span
23 or 25 hours during daylight saving transitions. A missing midnight starts at the first real local instant;
a repeated midnight uses the earliest occurrence. Skipped days and rare historical day boundaries that cannot
be represented by one continuous interval are rejected. Historical offsets with seconds are returned in UTC,
so JSON serialization does not lose offset precision. The server environment must provide IANA time zone data.

For each nutrient:

- `target`: current daily goal.
- `consumed`: total from the user's diary for the requested day, independent of pagination.
- `remaining`: target minus consumed; may be negative.
- `percentage`: consumed divided by target, multiplied by 100; may exceed 100.
  A zero target produces JSON `null` instead of a percentage.

An empty diary day returns zero consumption. Decimal values are serialized as strings without a
guaranteed fixed scale or explicit percentage rounding.

Progress is calculated on demand using existing goals and diary summary services; no separate
progress table is needed. Historical days are compared against the **current** goal and current
product nutritional values. Goal history and weekly/monthly progress are not implemented yet.

### Errors

- `401 Unauthorized`: missing or invalid access token.
- `404 Not Found`: no goal exists for the current user (GET, DELETE, or progress).
- `422 Unprocessable Content`: invalid goal data, date, or time zone, including skipped calendar days.
- Successful responses and handled validation and not-found errors include `Cache-Control: no-store`.

## Testing

MacroTrack uses pytest and FastAPI's TestClient.

### 1. Create the Test Database

The test suite is configured to connect to a separate database named `macrotrack_test`.

With the example environment configuration from the setup section, create it using:

```bash
docker compose exec db psql -U macrotrack -d macrotrack -c "CREATE DATABASE macrotrack_test;"
```

If your local `POSTGRES_USER` is different, replace `macrotrack` after `-U` with the configured username.

This database needs to be created only once for a given PostgreSQL data volume.

### 2. Apply Migrations to the Test Database

```bash
POSTGRES_DB=macrotrack_test uv run --env-file .env alembic upgrade head
```

This applies the schema migrations to the test database instead of the main application database.

### 3. Run Tests

```bash
uv run --env-file .env pytest -v tests/
```

The test suite covers:

- Administrator authentication requirements and basic product read endpoints.
- Nonexistent products and invalid or out-of-range product identifiers.
- Password hashing and verification.
- User registration service behavior, including duplicate and case-insensitive usernames.
- Pydantic password-length boundaries (8–128 characters).
- User registration HTTP responses (`201` and `409`) and checks that passwords are absent from responses.

The test infrastructure in `tests/conftest.py` creates a single PostgreSQL engine per pytest session, targeting
`macrotrack_test`, and disposes it at the end of the session. All session factories use the same SQLAlchemy
configuration as the application, including `expire_on_commit=False`.

- Ordinary API and service tests use `db_session_factory`, bound to a function-scoped connection and outer
  transaction, with `join_transaction_mode="create_savepoint"`. The `db_session` fixture and the FastAPI
  dependency override both create sessions from this factory. The outer transaction is rolled back after
  the test, even when application code calls `session.commit()`.
- Concurrency tests use `independent_session_factory`, bound directly to the test engine. Each call creates
  a separate session with its own transaction. These tests perform real commits and explicitly delete
  their committed test data during fixture teardown.

Both modes share the engine, not a Session instance. Ordinary tests must not run concurrent requests on
their shared connection; use independent sessions for concurrency tests. After changes made in a different
session, use an explicit refresh or a fresh session when inspecting already loaded ORM objects.

Diary tests also cover owner isolation, invalid portions and periods, product replacement, moving entries
between days, decimal aggregation, empty summaries, DST transitions, pagination, and concurrent partial updates
with independent PostgreSQL sessions. Product tests cover CRUD, administrator authorization, name normalization, case-insensitive conflicts,
referenced-product deletion, validation, pagination, and literal substring search.

Nutrition goal tests cover database constraints, schema validation, atomic upsert, ownership, deletion,
and API authorization. Progress tests cover decimal calculations, zero targets, exceeded goals,
empty days, calendar boundaries, DST transitions, invalid dates and time zones, and end-to-end
integration with the food diary and goal endpoints.

### 4. Run Ruff and mypy

```bash
uv run ruff check .
```

Ruff checks the code against the linting rules defined in `pyproject.toml`.

```bash
uv run mypy
```

mypy performs strict static type checking of `src/macrotrack`.

## Continuous Integration

MacroTrack uses GitHub Actions to automatically validate code changes.

Workflow configuration:

```text
.github/workflows/ci.yml
```

The workflow runs when a Pull Request targets the `main` branch.

### CI Pipeline

1. Check out the repository.
2. Install uv.
3. Install Python 3.14.
4. Synchronize dependencies using `uv.lock`.
5. Run Ruff and mypy.
6. Create the test database in the isolated PostgreSQL 18 service (Redis 8 is also available).
7. Apply Alembic migrations.
8. Run pytest.

The workflow uses temporary database credentials and an isolated test environment.

A failed linting or testing command causes the CI job to fail, making problems visible before merging a Pull Request.

## Development Workflow

The project follows a feature-branch development approach.

A typical workflow is:

1. Create a new branch from `main`.
2. Implement the feature.
3. Run local checks.
4. Commit and push changes.
5. Open a Pull Request into `main`.
6. Review the changes and CI results.
7. Merge the Pull Request.
8. Delete the completed feature branch.

This approach helps keep the main branch organized and makes changes easier to review.

## Roadmap

**Phase 1 — Product Catalog**

- [x] PostgreSQL integration
- [x] Product ORM model
- [x] Alembic migrations
- [x] Product CRUD endpoints
- [x] Admin API key authentication
- [x] Request and response validation
- [x] Basic automated tests
- [x] GitHub Actions CI
- [x] Expanded integration test coverage

**Phase 2 — User and Nutrition Management**

- [x] User model, registration service, and `POST /users` endpoint
- [x] Password hashing and registration validation
- [x] User login and token-based authentication
- [x] Authenticated user profile endpoint
- [x] User-specific nutrition authorization
- [x] Personal calorie and macronutrient goals

**Phase 3 — Food Diary**

- [ ] Meals
- [x] Food entries with quantities in grams
- [x] Daily calorie and macronutrient totals
- [x] Paginated diary history
- [x] Daily nutritional progress against personal goals
- [ ] Weekly and monthly nutritional progress
- [ ] Historical nutrition goals

**Phase 4 — Future Improvements**

- [ ] Product submission and administrator approval
- [x] Product name search and pagination
- [x] Transaction-based database test isolation
- [ ] Expanded test coverage
- [ ] Additional documentation
- [ ] Deployment

## Project Status

**Status: Active development — MVP**

The backend supports the product catalog, user registration, access and refresh tokens, login rate limiting,
food diary CRUD, nutritional summaries, personal daily goals, and daily progress tracking.
Weekly and monthly progress, historical goals, and deployment are upcoming.

## Author

**Valeriy Tuhashvili**

GitHub: [VTuhashvili98-lab](https://github.com/VTuhashvili98-lab)

---

*MacroTrack is a backend portfolio project developed to practice production-oriented Python development, API design,
database management, testing, and CI/CD.*
