# MacroTrack

**MacroTrack** is a RESTful API for nutrition and macronutrient tracking, built with Python and FastAPI.

The project is designed to help users monitor their daily calorie intake and macronutrients: protein, fat, and
carbohydrates.

MacroTrack is currently under active development. The API includes a product catalog with nutritional values per
100 grams, user registration, token-based authentication, Redis-backed authentication rate limiting, and a personal food
diary with automatic nutritional calculations and totals for a selected time period, personal daily nutrition goals,
and timezone-aware daily, weekly, and monthly progress tracking.

The project also serves as a practical backend development portfolio project, focusing on API design, relational
databases, database migrations, automated testing, and continuous integration.

## Frontend design

The [mobile-first PWA specification and API audit](docs/ui-ux.md) (in Russian) maps the
planned screens, user flows, error states and acceptance criteria to the existing FastAPI routes.

## Catalog data

The [generic food catalog](docs/generic-food-catalog.md) bundles 628 unbranded
foods with Russian names and USDA SR Legacy nutrition per 100 g. Run
`uv run python -m macrotrack.catalog --usda --dry-run` to preview it.

See [Open Food Facts audit and import](docs/open-food-facts.md) for the optional
bulk catalog tool. The default command works offline without a database.
Applying a snapshot is a separate operator action. The API never contacts
Open Food Facts during a request.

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
| Redis 8        | Authentication rate limiting                  |
| uv             | Dependency and Python environment management  |
| pytest         | Automated testing                             |
| Ruff           | Code linting and formatting                    |
| mypy           | Static type checking                          |
| GitHub Actions | Continuous integration                        |
| pwdlib / Argon2 | Password hashing                              |

## Features

### Implemented

**Product Catalog**

- Create products with nutritional information.
- Retrieve products with bounded pagination, stable sorting, and search by name or brand.
- Retrieve an individual product by ID.
- Partially update an existing product.
- Delete products.
- Save products in a personal favorites list with search and pagination.
- Store nutritional values per 100 grams.
- Support an optional product brand.
- Allow shared product names and reject duplicate catalog entries in PostgreSQL.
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
- Copy an entry, a meal category or an entire local day to another date.
- Categorize entries by meal, filter the diary and calculate totals by meal type.
- Record a product, portion weight in grams, and timezone-aware consumption time.
- Restrict all diary operations to the authenticated user's own entries.
- Calculate calories, protein, fat, and carbohydrates from the product or recipe snapshot stored with each diary entry.
- Aggregate nutritional totals for a selected time period in PostgreSQL.
- Paginate diary entries with bounded `limit` and `offset` parameters.
- Prevent deletion of products referenced by food entries.

**Nutrition Goals and Progress**

- Create, retrieve, replace, and delete one daily nutrition goal per user.
- Serialize goal changes per user and archive prior versions in the same transaction.
- Calculate daily, weekly, and monthly progress for calories, protein, fat, and carbohydrates.
- Keep goal history and use the applicable goal for each local day.
- Support calendar days in named IANA time zones, including daylight saving transitions.
- Report consumed amounts, remaining amounts, and completion percentages.

**Authentication and Security**

- Refresh-token family management and absolute session expiry.
- Short-lived JWT access tokens and rotating refresh tokens in HttpOnly cookies.
- SHA-256 hashes of refresh tokens in PostgreSQL; CSRF protection for authentication requests.
- Redis-backed per-IP rate limiting for registration, login and refresh.
- Independent liveness and readiness endpoints, with PostgreSQL and Redis connectivity checks.
- Structured JSON HTTP logs, request IDs, sanitized exception stack traces and administrator-only HTTP metrics.
- Centralized validation error handling without raw input or exception context.
- Successful user, diary, recipe, favorites, analytics and goal responses use `Cache-Control: no-store`. Handled HTTP and validation errors use the same policy.

**Database Management**

- PostgreSQL persistence using SQLAlchemy.
- Database schema versioning with Alembic.
- Database initialization through migrations.

**Code Quality and Testing**

- Automated tests with pytest and FastAPI TestClient.
- A separate PostgreSQL database for testing with per-test transaction rollback and SQLAlchemy savepoints.
- Tests for registration service logic, HTTP responses, password hashing, and schema validation.
- Ruff linting and formatting checks, and strict mypy checks.
- PostgreSQL integration tests covering diary ownership, aggregation, pagination, and concurrent updates.
- GitHub Actions CI for pull requests targeting `main` and pushes to `main`, using locked dependencies.

### Planned

Future meal grouping refers to separate meal events, such as two individual snacks on one day.
The diary already supports grouping by category.

- Optional meal grouping and additional portion units.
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
│   │   ├── favorites.py
│   │   ├── food_entries.py
│   │   ├── health.py
│   │   ├── nutrition_analytics.py
│   │   ├── nutrition_goals.py
│   │   ├── products.py
│   │   ├── recipes.py
│   │   └── users.py
│   ├── auth.py
│   ├── config.py          # Centralized application configuration
│   ├── database.py
│   ├── dependencies.py   # Shared FastAPI dependencies
│   ├── main.py            # Application assembly and exception handlers
│   ├── redis_client.py
│   ├── security.py
│   ├── time_utils.py     # UTC and calendar-day boundary handling
│   └── tokens.py
├── tests/
│   └── conftest.py       # Integration test engines, sessions and dependency overrides
├── .env.example
├── alembic.ini
├── compose.yaml
├── pyproject.toml
├── README.md
└── uv.lock
```

## Architecture

HTTP requests are handled by FastAPI routers. Shared dependencies supply a database session, authenticate
users or administrators, and apply authentication policies. Pydantic schemas validate request data and
serialize responses. Service functions implement business rules and SQL queries using SQLAlchemy models
and PostgreSQL; Redis stores the temporary authentication rate-limit counters.

Each request uses its own SQLAlchemy session via `get_session()`. The outer write operation uses
`write_transaction(session)` to commit once or roll back on failure, including a failed commit.
The helper accepts an existing transaction started by a read. Do not nest it. Token helpers
participate in the transaction owned by the authentication route. Session cleanup never commits. Application
and test session factories share `expire_on_commit=False`. Tests use separate PostgreSQL and Redis databases.

Configuration is centralized in `config.py`. Immutable, validated settings are cached per process; secrets
are represented by `SecretStr` to reduce accidental disclosure in representations. Fixed API policies are
constants, not deployment settings. `time_utils.py` centralizes safe UTC conversion and calendar-day boundary
handling; the diary uses half-open time intervals and timezone-aware timestamps.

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

For a fresh setup, copy the example configuration to a local `.env` file (do not overwrite an existing one):

```bash
cp .env.example .env
```

Replace the example credentials and keys with your own local values. Generate two independent strong secrets
(for example, run `openssl rand -hex 32` once for each secret).

All deployment settings are defined and validated in `src/macrotrack/config.py` using pydantic-settings.
Settings are grouped into database, Redis, authentication, session cleanup, and health probe configuration. Environment variables override
values from the project-root `.env` file; unspecified optional settings use the defaults below.
Run the application and migrations from the project root, and restart the application after changing configuration.
The API rejects missing required settings, short or identical secrets, invalid ports, timeouts and authentication limits at startup.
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
| `HEALTH_CHECK_TIMEOUT_SECONDS` | `2.0` | Timeout budget per dependency (positive, at most 30 seconds) |
| `JWT_SECRET_KEY` | Required | JWT signing secret, at least 32 UTF-8 bytes |
| `ADMIN_API_KEY` | Required | Independent administrator bearer key, at least 32 UTF-8 bytes |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | Access token lifetime (1–525600 minutes) |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `30` | Sliding refresh lifetime (1–3650 days) |
| `AUTH_SESSION_EXPIRE_DAYS` | `90` | Absolute lifetime of a new login session (1–3650 days) |
| `AUTH_SESSION_RETENTION_DAYS` | `7` | Keep terminal sessions for this many days (0–3650; 0 permits immediate cleanup) |
| `AUTH_CLEANUP_BATCH_SIZE` | `1000` | Maximum families deleted per transaction (1–10000) |
| `AUTH_CLEANUP_INTERVAL_SECONDS` | `3600` | Delay between cleanup runs in watch mode (60–604800 seconds) |
| `REFRESH_COOKIE_SECURE` | `true` | Secure cookie flag (true or false) |
| `LOGIN_RATE_LIMIT` | `5` | Allowed login attempts (positive 32-bit integer) |
| `LOGIN_RATE_WINDOW_SECONDS` | `60` | Login window in seconds (positive 32-bit integer) |
| `REGISTRATION_RATE_LIMIT` | `5` | Allowed registration requests per IP (positive 32-bit integer) |
| `REGISTRATION_RATE_WINDOW_SECONDS` | `60` | Registration window in seconds (positive 32-bit integer) |
| `REFRESH_RATE_LIMIT` | `30` | Allowed refresh requests per IP (positive 32-bit integer) |
| `REFRESH_RATE_WINDOW_SECONDS` | `60` | Refresh window in seconds (positive 32-bit integer) |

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
uv run --locked --env-file .env alembic upgrade head
```

This applies the available migrations to the database specified by `POSTGRES_DB`.

For review, generate an offline PostgreSQL script with `uv run --locked alembic upgrade head --sql > migration.sql`.
This starts at an empty database. For an existing database, specify the current revision as the start
of the range, for example `a7d29e4c61b8:head`. Offline product normalization uses a set-based SQL
update. The online upgrade processes batches. Both reject blank names and normalized duplicates.
After applying migrations, run `uv run --locked alembic check` against the upgraded database.

### 6. Start the API

Run the FastAPI application:

```bash
uv run --locked --env-file .env uvicorn macrotrack.main:app --reload --no-access-log
```

The API will be available at:

http://127.0.0.1:8000

Interactive API documentation:

- Swagger UI: http://127.0.0.1:8000/docs
- ReDoc: http://127.0.0.1:8000/redoc

The `--reload` option is intended for local development. Keep `--no-access-log` when
running Uvicorn in production: MacroTrack already emits structured access logs
without raw URLs.

## API Endpoints

### Health Checks

| Method | Endpoint | Purpose | Success | Dependency failure |
|--------|----------|---------|---------|--------------------|
| GET | `/health/live` | Liveness: the API process can respond | 200 | Does not check dependencies |
| GET | `/health/ready` | Readiness: PostgreSQL and Redis respond | 200 | 503 |
| GET | `/health` | Legacy PostgreSQL-only connectivity check | 200 | 503 |

All three endpoints are public, require no authentication and return
`Cache-Control: no-store`. Liveness and the legacy endpoint preserve the
simple response format: `{"status": "ok"}` on success. The legacy endpoint
returns `{"status": "unavailable"}` if PostgreSQL is unreachable.

Readiness runs PostgreSQL `SELECT 1` and Redis `PING` concurrently:

```json
{
  "status": "ok",
  "postgresql": "ok",
  "redis": "ok"
}
```

If either check fails or times out, readiness returns HTTP 503 with the
affected dependency marked `"unavailable"` (the other dependency is still
checked). For example, when Redis is down:

```json
{
  "status": "unavailable",
  "postgresql": "ok",
  "redis": "unavailable"
}
```

No exception texts, connection strings, addresses or credentials are included.
The probes use the configured database and Redis server, with short-lived
asynchronous connections independent of the synchronous application pools.
They do not write data or use the rate limiter. PostgreSQL uses a server-side
statement timeout as well as the asynchronous deadline; Redis also honors its
configured connect and socket timeouts without retries.
`HEALTH_CHECK_TIMEOUT_SECONDS` limits the work for each probe (default 2 seconds);
driver cancellation and connection cleanup can add some time to the response.
The probes verify basic connectivity, not schema version, business queries,
Redis write permissions, or saturation of the application's connection/thread pools.

Use `/health/live` for an orchestrator's liveness probe (restart a stuck process)
and `/health/ready` for readiness (stop sending traffic while a dependency is down).
Do not configure readiness as liveness: a PostgreSQL or Redis outage should not
cause the API process to repeatedly restart. Configure the external probe timeout
with enough margin for the configured dependency timeout and driver cleanup;
probe both endpoints periodically, rather than on every application request.

To inspect the endpoints while the API is running:

```bash
curl -i http://127.0.0.1:8000/health/live
curl -i http://127.0.0.1:8000/health/ready
```

### Logging and Monitoring

Every HTTP request processed by the application receives a new server-generated
UUID4 identifier in the `X-Request-ID` response header. Incoming IDs are ignored
to prevent spoofing and log injection. The same ID is available through
`request.state.request_id` and `macrotrack.observability.middleware.get_request_id()`
during request handling, including synchronous endpoints.

The API writes one structured JSON record per finished request to stdout
(in both development and production), for example:

```json
{
  "timestamp": "2026-01-01T12:00:00+00:00",
  "level": "INFO",
  "event": "http.request",
  "request_id": "198b55e087b9428e96db4b9674968bfd",
  "method": "GET",
  "route": "/products/{product_id}",
  "status_code": 200,
  "duration_ms": 12.4,
  "outcome": "completed",
  "exception": null
}
```

- `route` is the registered route template, never the requested URL. Unknown
  routes use `<unmatched>`; nonstandard HTTP methods use `OTHER`.
- Normal responses are INFO; HTTP 4xx and aborted requests are WARNING; HTTP 5xx
  and unhandled exceptions are ERROR. Handled errors are not recorded as
  unhandled exceptions.
- The duration uses a monotonic clock and includes application processing and
  response sending (including streaming and background work before the ASGI
  call returns), not just endpoint execution or network delivery to the client.
- Unhandled exceptions before response headers are sent produce a generic
  HTTP 500 with `Cache-Control: no-store` and the request ID. The error record
  includes the exception type and up to 32 stack frames (module, function and
  line). It intentionally omits exception messages, source lines, local variables
  and chained exception details. If headers have already been sent, the
  original status cannot be changed: the failure is logged with
  `outcome: "error"` and the server terminates any incomplete response.
- Cancellations and detected disconnected transports are recorded as
  `outcome: "aborted"`. If no response status was announced, the status is null.

Logs do not include raw URLs, path parameters, query strings, IP addresses,
headers, cookies, request or response bodies, user IDs, passwords, tokens or
database connection strings. Standard Uvicorn access logging is disabled during
the application lifespan to avoid duplicate, potentially sensitive raw-URL logs.
The supported Uvicorn command also uses `--no-access-log`. Server lifecycle
logs, other libraries, background cleanup and reverse proxies have their own
logging configuration; do not enable raw request logging or SQL parameter
logging in production. Configure external log collection, rotation and retention
at deployment. The JSON diagnostic logger writes synchronously to stdout.

#### Metrics

| Method | Endpoint | Access |
|--------|----------|--------|
| GET | `/metrics` | Administrator bearer key |

The endpoint is not public, does not require PostgreSQL or Redis, and returns
`Cache-Control: no-store`. An ordinary user access token is not sufficient.
It provides Prometheus-compatible plain text without adding a monitoring
dependency or starting a monitoring server:

| Metric | Meaning |
|--------|---------|
| `macrotrack_http_requests_total{status_class}` | Finished requests, grouped by HTTP status class (or `none` if no status was sent) |
| `macrotrack_http_server_errors_total` | Requests with an HTTP 5xx response or unhandled exception, counted once |
| `macrotrack_http_exceptions_total` | Requests with unhandled exceptions, including failures after response headers |
| `macrotrack_http_aborted_total` | Cancelled or incomplete requests without an unhandled exception |
| `macrotrack_http_in_flight` | HTTP requests currently being handled |
| `macrotrack_http_request_duration_seconds` | Cumulative latency histogram with buckets, total count and sum in seconds |

Counters and the histogram use fixed-size, thread-safe, process-local state;
there are no user IDs, request IDs, URLs or other variable labels. No database
writes are performed. Health checks and metrics requests themselves are included;
a scrape sees itself in the in-flight gauge, but only completed earlier requests
in the counters. The metrics reset when a process restarts; each worker has its
own counters. Aggregate across independently scraped instances/workers when
deploying multiple processes; do not treat repeated scrapes through a load
balancer as one monotonic counter. Central dashboards, alerting, persistent
storage and multi-worker aggregation are deferred to deployment.

Inspect the request ID with:

```bash
curl -i http://127.0.0.1:8000/health/live
```

Inspect metrics using Swagger's administrator authorization or the following
local-development command, with `ADMIN_API_KEY` already set in your shell:

```bash
curl -i -H "Authorization: Bearer ${ADMIN_API_KEY}" http://127.0.0.1:8000/metrics
```

Use HTTPS and restrict access to the monitoring endpoint in production.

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
| `name`     | String         | Display name, may be shared      |
| `brand`    | String or null | Optional brand                   |
| `calories` | Decimal        | Kilocalories per 100 g           |
| `protein`  | Decimal        | Protein in grams per 100 g       |
| `fat`      | Decimal        | Fat in grams per 100 g           |
| `carbs`    | Decimal        | Carbohydrates in grams per 100 g |

All nutritional values must be non-negative, at most 999999.99, and have at most two decimal places.
POST and PATCH reject unknown fields. Names and brands preserve capitalization, with leading and
trailing whitespace removed and internal whitespace collapsed to single spaces. A blank brand is stored
as null. Blank names and NUL characters in names, brands and search are rejected.
PATCH requires at least one field and permits explicit null only for brand.

PostgreSQL rejects a duplicate when the name, brand and all four nutritional values per 100 g
match an existing product. Name and brand comparisons ignore case. Two missing brands compare equal,
and decimal formatting makes no difference (e.g. 3 and 3.00). POST and PATCH return 409 Conflict for
duplicates. Deleting a product referenced by a recipe or diary entry also returns 409.

For example, two products named `Молоко 3,2%` can have different brands such as `Простоквашино`
and `Домик в деревне`. The same brand can also have variants with different nutritional values.
Use the product ID when selecting a result for recipes, favorites or the diary.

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
| `search` | Optional words or word prefixes across name and brand, case-insensitive, 1–200 characters, not blank |
| `limit` | Page size, 1–100; default 100 |
| `offset` | Matching rows to skip, 0–2147483647; default 0 |

Search [ranks matches](docs/catalog-search.md) before pagination. Without a query, the JSON array
is ordered by lower(name) and id. All words must match, in any order. Russian е and ё are
equivalent. For example, `рис вареный` finds `Рис белый длиннозёрный варёный` and
`рис` skips `пористый`. Percent, underscore and slash are literal characters.
Offset pagination can shift when products change between requests. Invalid parameters return 422.

For example, `GET /products?search=деревне` finds products by the brand `Домик в деревне`.
A product matching both fields appears once. Favorites use the same search rules.

Apply Alembic revision `c47d5b26af31` before using the updated API. It normalizes existing brand
whitespace and replaces the name-only unique index. Product IDs and references stay intact.
Downgrading requires unique names ignoring case. If several products share a name, PostgreSQL
aborts the downgrade without deleting or merging rows. Resolve the naming conflicts before retrying.
Downgrading does not restore original brand whitespace.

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

### Favorite products

Use a user access token (`Authorization: Bearer ACCESS_TOKEN`). The authenticated user owns each
favorite. No request body or user ID is required.

| Method | Endpoint | Result |
|---|---|---|
| GET | `/favorites?search=milk&limit=20&offset=0` | 200 with current product details, or `[]` |
| PUT | `/favorites/{product_id}` | 204 even if already saved, 404 if the product does not exist |
| DELETE | `/favorites/{product_id}` | 204 even if already absent |

Search, sorting and pagination follow the catalog rules. Removing a favorite leaves the catalog
and diary unchanged. Deleting a user or an eligible product removes its favorite links automatically.
The diary still prevents deletion of referenced products. Apply Alembic revision `a9c47b85e213`
before starting this version. Downgrading drops all favorite links.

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

Both `POST /users` and `POST /auth/login` accept only `username` and `password`. Unknown fields return `422`.

Registration creates an account but does **not** log the user in or issue access/refresh tokens.

## Authentication

Product creation, updates, and deletion require an administrator API key.

Protected endpoints expect the following HTTP header:

```http
Authorization: Bearer YOUR_ADMIN_API_KEY
```

The API key is read from the `ADMIN_API_KEY` environment variable.

Requests without valid administrator credentials receive HTTP `401 Unauthorized`.

Only product catalog reads and the health checks are public GET endpoints. Favorites, the user profile and all food diary
endpoints, including nutrition goals and progress, require a valid user access token. The monitoring endpoint requires the administrator key.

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
a lifetime of up to 30 days by default. The database stores only its SHA-256 hash.
Every login creates an independent refresh-token family in `auth_sessions`. Successful rotation consumes the
old token and issues a successor in that family atomically. The sliding refresh lifetime is capped by the
fixed absolute session deadline (90 days by default); access JWT expiry and refresh cookie Max-Age are
also capped by that deadline. Changing the setting affects new sessions only.
Reusing a consumed token revokes the entire family, including its latest token, and returns 401.
The revocation is committed before the error response; concurrent requests serialize on the family row.
Other login sessions are unaffected. A lost refresh response or simultaneous refreshes may require login again.
Responses containing tokens have `Cache-Control: no-store`.

The browser stores and attaches the cookie automatically. A frontend should keep the access token in memory,
send it in the Authorization header, and coordinate refresh calls so only one is in flight at a time. Refresh
requests have no JSON body. Login, refresh, and logout require the custom header `X-CSRF-Protection: 1` to prevent
simple cross-origin requests. This assumes a same-origin frontend, or a strict trusted-origin CORS allowlist if
cross-origin access is added later. Never enable credentialed CORS for untrusted origins. HttpOnly does not prevent
malicious same-origin scripts from making authenticated requests.

For production use HTTPS and keep `REFRESH_COOKIE_SECURE` at its secure default. Only for local HTTP development,
set `REFRESH_COOKIE_SECURE=false` in your local .env if your browser or HTTP client does not accept Secure cookies
over loopback HTTP. Automated integration tests use HTTPS URLs. Do not disable Secure in production.

Logout returns `204 No Content`, revokes the family of a valid or previously rotated refresh token, and expires its cookie.
It is idempotent even if the cookie is missing or invalid. Refresh and logout acquire the same PostgreSQL
session-row lock before locking token rows. If logout commits first, refresh returns 401 without issuing a
successor. If refresh commits first, logout using even the old consumed token revokes its successor.
Separate login sessions are unaffected. Concurrent integration tests verify both orderings using independent
connections and PostgreSQL's lock-wait information, and verify that a delayed successful refresh response
arriving after logout cannot restore the revoked refresh session.

A delayed response may still contain an obsolete refresh cookie and an already-issued access JWT.
The frontend must stop scheduling refreshes when logout begins, clear its in-memory access token, ignore
late refresh results, and coordinate across tabs. The server rejects the revoked refresh cookie even if it
is restored by response ordering. Already-issued access tokens remain valid until expiry (15 minutes by
default, capped by the absolute deadline); immediate access-token invalidation is not implemented.
See [security review](docs/security-review.md) for deployment limitations.

Authentication rate limits use independent Redis fixed-window counters keyed by the ASGI client IP:

| Endpoint | Default requests per IP | Window |
|---|---:|---:|
| `POST /users` (registration) | 5 | 60 seconds |
| `POST /auth/login` | 5 | 60 seconds |
| `POST /auth/refresh` | 30 | 60 seconds |

The limits run before password hashing/verification or token rotation; requests reaching the guard
count regardless of whether they succeed. For login and refresh the CSRF header is checked first.
Missing or invalid refresh cookies count if the CSRF check passes. Requests rejected during initial
JSON decoding may not reach the guard. Counters start on the first request and expire without renewal.
Excess requests receive `429` with `Retry-After` (the full configured window, a conservative wait).
Missing client addresses or Redis errors return `503` instead of bypassing the limit. Rate-limit
responses have `Cache-Control: no-store`. A blocked refresh does not rotate or revoke the cookie.
Logout is deliberately not rate-limited so a user can always attempt to revoke the session.

The application does not directly trust forwarding headers. Configure trusted reverse proxies
correctly in production; IP-only limits do not prevent distributed abuse and shared IPs share a quota.
Tune the limits for expected usage and add gateway-level controls as needed.

**Migration:** revision `a32f9d04c8b1` intentionally invalidated pre-family refresh tokens because their
original rotation lineage could not be recovered. Downgrading that revision also invalidates refresh tokens.
The subsequent cleanup index migration does not revoke existing sessions.

### Scheduled authentication session cleanup

The maintenance job deletes whole families only when either their absolute expiration or their revocation
timestamp is at or before the current UTC time minus the configured retention period (7 days by default).
An unrevoked family with a future absolute deadline is preserved even if its individual tokens are expired
or consumed; their hashes remain necessary for replay detection. PostgreSQL cascades deletions to the
family's refresh-token rows, not to the user or their diary. Access JWT behavior is unchanged.

Apply database migrations before starting maintenance. Run one cleanup pass manually or from an external
scheduler:

```bash
uv run python -m macrotrack.session_cleanup
```

For automatic hourly cleanup, run the independent maintenance process:

```bash
uv run python -m macrotrack.session_cleanup --watch
```

The watcher runs immediately, then waits `AUTH_CLEANUP_INTERVAL_SECONDS` after each pass. It uses only
database credentials, not Redis or authentication secrets. Deploy and supervise it separately from the
API (or schedule the one-shot command with cron/systemd); it is deliberately not started by FastAPI
workers or the database-only Compose configuration. A database error makes the one-shot command exit
with a nonzero status; watch mode logs the error type and retries on the next interval. Monitor the
maintenance process and database growth. Ctrl-C stops watch mode.

Each transaction deletes at most `AUTH_CLEANUP_BATCH_SIZE` family rows in primary-key order. The query
uses the same family row lock as refresh/logout with `FOR UPDATE SKIP LOCKED`; busy families are left
for a later run and multiple maintenance processes cannot delete the same family twice. The expiry and
revocation indexes support the eligibility query. The command reports the number of deleted families,
not token identifiers or credentials. Cleanup is irreversible; use a longer retention window or a
separate security audit log if operational requirements call for it. Retention changes take effect on the
next process start.

## Personal recipes

Use a Bearer access token. Each recipe belongs to its creator. Create one with `POST /recipes`:

```json
{
  "name": "Pasta with chicken",
  "cooked_weight_grams": 1100,
  "ingredients": [
    {"product_id": 1, "grams": 300},
    {"product_id": 2, "grams": 400}
  ]
}
```

Use 1–100 distinct catalog products. Weights are positive grams with up to two decimal places.
Weigh the finished dish separately to account for water absorbed or lost during cooking.
For each nutrient, sum the current catalog values multiplied by ingredient grams divided by 100.
Scale this unrounded total by the requested weight divided by the finished weight. Round only
the results to two decimal places, with ties rounded up.

- `GET /recipes?limit=10&offset=0` lists personal recipes, newest ID first.
- `GET /recipes/{recipe_id}?grams=200` returns ingredients, `total`, `per_100g` and `portion`.
  Omitting grams leaves the portion null. This calculation does not create a diary entry.
- `PATCH /recipes/{recipe_id}` changes any supplied fields. An ingredients array replaces the
  entire composition atomically. Empty patches, duplicate products and null values return 422.
- `DELETE /recipes/{recipe_id}` removes the recipe and its ingredient links (204).

Missing products and inaccessible recipes return 404. Deleting a catalog product still used by
a recipe returns 409. Editing a product's nutritional values changes future recipe calculations.

## Food Diary API

All endpoints require the current user's access token:

```http
Authorization: Bearer ACCESS_TOKEN
```

| Method | Endpoint | Description |
|---|---|---|
| POST | `/food-entries` | Create an entry |
| POST | `/food-entries/copy` | Copy entries to another date |
| GET | `/food-entries` | List entries in a time period, with pagination |
| GET | `/food-entries/summary` | Calculate total calories and macronutrients for a period |
| GET | `/food-entries/summary/by-meal` | Group nutrient totals by meal type for a period |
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

Successful creation returns `201 Created` with the entry ID, product or recipe ID and name, portion weight, consumption
and creation timestamps, and calculated nutritional values. The portion must be positive, no greater than
999999.99 grams, and have at most two decimal places. The product must exist, or the recipe must belong to the authenticated user. For both POST and PATCH, source IDs must be a JSON
integer from 1 to 2147483647. Booleans, strings and floating-point values return `422`. The user ID is derived from
the access token, never accepted from the request body.

`eaten_at` must be an ISO 8601 datetime with an explicit UTC offset or `Z`. Numeric Unix timestamps,
naive datetimes and timestamps that cannot be represented in UTC (years 1–9999) are rejected with 422.
Timestamps are normalized to UTC before storage, and PostgreSQL connections use UTC.

To log a personal recipe instead, use the same endpoint with exactly one source:

```json
{
  "recipe_id": 12,
  "grams": "150.00",
  "eaten_at": "2026-12-15T12:30:00+03:00",
  "meal_type": "lunch"
}
```

Responses contain both source ID/name pairs; the unused pair is null. Unknown or other users'
recipe IDs return 404. POST requires exactly one ID; PATCH accepts at most one.
PATCH accepts any nonempty subset of `product_id`, `recipe_id`, `grams`, `eaten_at`, and `meal_type`; explicit nulls and extra fields are rejected.
Successful updates return `200 OK`, and successful deletion returns `204 No Content`.

### Copy entries

Send one of the following JSON bodies to `POST /food-entries/copy` with a user bearer token.

Copy one of your entries:

```json
{"scope":"entry","entry_id":42,"target_day":"2026-12-16","timezone_name":"Europe/Moscow"}
```

Copy all breakfasts on a local date (any supported meal category is allowed):

```json
{"scope":"meal","source_day":"2026-12-15","target_day":"2026-12-16","timezone_name":"Europe/Moscow","meal_type":"breakfast"}
```

Copy a full day, including uncategorized entries:

```json
{"scope":"day","source_day":"2026-12-15","target_day":"2026-12-16","timezone_name":"Europe/Moscow"}
```

The API returns `201` with a count such as `{"copied_count": 3}`. Copies have new IDs and creation
timestamps. Product references, saved names and nutrient values, grams, categories and local clock times are preserved. Both dates use
the supplied IANA zone. Source days run from local midnight to the next day (exclusive). Repeated
target times use the first occurrence. If a time does not exist, the entire request fails with 422.

The operation appends to the destination. Existing entries remain unchanged. Repeating the request
adds more copies, so avoid automatic retries. The limit is 1,000 entries per operation, independent
of list pagination. There is no partial copy. Invalid input, identical dates, unsupported calendar
boundaries and oversized selections return 422. Missing, inaccessible or empty sources return 404.

### Meal categories

POST and PATCH accept `meal_type`: `breakfast`, `lunch`, `dinner`, `snack`, or `unassigned`.
Omitting it on POST defaults to `unassigned`. PATCH preserves the category when omitted.
Send `{"meal_type": "unassigned"}` to clear it. Unknown categories and explicit null return 422.
Apply `uv run --locked alembic upgrade head` before starting the new API. Existing entries
become `unassigned`; downgrading removes the category data.

```http
GET /food-entries?start=2026-12-15T00:00:00Z&end=2026-12-16T00:00:00Z&meal_type=lunch
GET /food-entries/summary/by-meal?start=2026-12-15T00:00:00Z&end=2026-12-16T00:00:00Z
```

The grouped summary returns an array of `meal_type`, `calories`, `protein`, `fat`, and `carbs`
objects for the current user, sorted by category name. Each category present in the entire
half-open interval appears once, including unassigned entries. An empty interval returns `[]`.
List pagination does not affect totals. The original summary still covers all categories.

### List entries and pagination

```http
GET /food-entries?start=2026-12-15T00:00:00%2B03:00&end=2026-12-16T00:00:00%2B03:00&limit=100&offset=0
```

| Parameter | Description |
|---|---|
| `start` | Required timezone-aware datetime, inclusive |
| `end` | Required timezone-aware datetime, exclusive |
| `limit` | Number of entries per page, 1–100; default 100 |
| `meal_type` | Optional category filter applied before pagination; omit to list all categories |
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
PostgreSQL query using `SUM` and `COALESCE`. Empty periods return zero for all four totals. Decimal
values are serialized as strings; clients should not assume a fixed number of decimal places.

### Diary history

When you add an entry, the server saves the product or recipe name and all four nutritional
values per 100 g at write time, even for a backdated entry. For recipes, these are the current
recipe calculation's per-100-g values rounded to two decimal places (as in the recipe response).
Scaling that snapshot may differ slightly from the live recipe's directly rounded portion. The portion calculation is
`saved nutrient per 100 g * grams / 100`. Catalog edits affect new entries and live recipes.
They leave existing entries, summaries, progress and analytics unchanged.

Changing grams, time or category keeps the snapshot. Resubmitting the same source ID also
keeps it. Choosing a different source replaces the ID, name and nutrients together. Copies
preserve the original snapshot, including for deleted recipes. The API rejects client-supplied
snapshot fields. Product-backed records still restrict product deletion (409); recipe IDs are
historical identifiers rather than foreign keys, so deleting a recipe does not delete diary history.
Both source types count toward meal summaries, analytics and daily/weekly/monthly progress.

Revision `d4fc682b9a10` fills existing entries from the catalog at migration time. Older
product versions cannot be recovered. Stop old writers before upgrading, since the new
columns are required. The migration rewrites and locks the diary table. Downgrading drops
the snapshots and loses historical values, so back up the database before rollback.

Revision `f2a1e7c803bd` adds recipe identity and widens snapshot numeric columns, retaining
existing product entries. Stop old application processes before upgrading. Downgrade is
intentionally blocked if any recipe diary entries remain, to prevent loss of history.

### Errors

- `401 Unauthorized`: missing or invalid access token.
- `404 Not Found`: nonexistent product or nonexistent/inaccessible recipe or diary entry.
- `422 Unprocessable Content`: invalid request fields, period, or pagination.
- Validation errors return `detail` as a list for request validation or a string for an invalid period.
- Successful diary responses and handled diary validation and not-found errors include `Cache-Control: no-store`.

## Nutrition Analytics API

```http
GET /nutrition-analytics?start=2026-12-14&end=2026-12-21&timezone_name=Europe/Moscow
Authorization: Bearer <access_token>
```

This example covers December 14 through 20 in Moscow. Supply local dates in
`YYYY-MM-DD` format and an IANA time zone. The first date is included and the
end date is excluded. Invalid zones, skipped calendar days and periods outside
1–366 days return `422`. No nutrition goal is required.

The response echoes the three parameters. `days` lists each local date in
chronological order with `day`, `calories`, `protein`, `fat` and `carbs`.
`totals` and `averages` contain the same four nutrients as decimal strings.
Empty days count as zero. For example, 2100 kcal over three days with one
empty day gives 700 kcal per day. Each day counts once even across DST changes.
Only the authenticated user's entries are included, using each diary entry’s saved nutrients.

## Nutrition Goals and Progress API

All endpoints require `Authorization: Bearer ACCESS_TOKEN`. The user ID is derived from the access token.

| Method | Endpoint | Description | Success |
|---|---|---|---|
| GET | `/nutrition-goals` | Retrieve the current daily goal | 200 |
| PUT | `/nutrition-goals` | Create or fully replace the daily goal | 200 |
| DELETE | `/nutrition-goals` | Delete the current goal | 204 |
| GET | `/nutrition-goals/history` | List historical and current goal versions | 200 |
| GET | `/nutrition-goals/progress` | Calculate daily, weekly, or monthly progress | 200 |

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

Each user has at most one current goal, stored with the user ID as its primary key and foreign key.
PUT returns the four targets plus timezone-aware `created_at` and `updated_at` timestamps.
GET returns the same response structure. Identical PUT requests are no-ops. Changes archive the
previous goal in `nutrition_goal_history` and start a new version atomically. DELETE closes the
active version and returns an empty response body; it does not erase history. The user row is
locked during writes to serialize simultaneous creates, updates and deletions.

### Goal history

`GET /nutrition-goals/history?limit=100&offset=0` returns the authenticated user's versions
(newest first, maximum limit 100). Each includes the four daily targets, `valid_from` (inclusive)
and `valid_until` (exclusive; null for the current goal). No goal returns an empty list.
Versions are recorded at server write time in UTC; backdating and future scheduling are not supported.
Changes within a day are all stored. Deleting the user cascades to all goal history.

Migration `e6b7c12a04f9` retains existing current goals and treats their existing `updated_at`
as the start of the known version. Earlier overwritten or deleted goals cannot be reconstructed.
Stop old writers before upgrading. Downgrade is blocked if archived versions exist.

### Calendar progress

```http
GET /nutrition-goals/progress?day=2026-12-15&timezone_name=Europe/Moscow
Authorization: Bearer ACCESS_TOKEN
```

| Parameter | Description |
|---|---|
| `day` | Required local date (YYYY-MM-DD) within the desired period |
| `period` | Optional `day` (default), `week`, or `month` |
| `timezone_name` | Required IANA time zone name, 1–255 characters |

Use the same endpoint and bearer token for longer periods:

```http
GET /nutrition-goals/progress?day=2026-12-15&timezone_name=Europe/Moscow&period=week
GET /nutrition-goals/progress?day=2026-12-15&timezone_name=Europe/Moscow&period=month
```

The week runs from Monday 14 December to Monday 21 December (exclusive) in this example.
The month runs from 1 December to 1 January (exclusive). Targets cover days with known goals, including future days while a goal is active.
The response contains one aggregate per nutrient, `goal_days` (days with a goal)
and `period_days` (all requested calendar days).
Omitting `period` is equivalent to `period=day`.

Example daily response:

```json
{
  "start": "2026-12-15T00:00:00+03:00",
  "end": "2026-12-16T00:00:00+03:00",
  "goal_days": 1,
  "period_days": 1,
  "calories": {"target": "3200", "consumed": "1600", "remaining": "1600", "percentage": "50"},
  "protein": {"target": "160", "consumed": "80", "remaining": "80", "percentage": "50"},
  "fat": {"target": "90", "consumed": "45", "remaining": "45", "percentage": "50"},
  "carbs": {"target": "437.5", "consumed": "218.75", "remaining": "218.75", "percentage": "50"}
}
```

The service accepts `day` only as a calendar date (not a Unix timestamp or datetime). It derives local calendar-day
boundaries using Python's `ZoneInfo`. The interval is half-open: `start <= eaten_at < end`. A day can span
23 or 25 hours during daylight saving transitions. A missing midnight starts at the first real local instant;
a repeated midnight uses the earliest occurrence. A period containing a skipped or discontinuous local day returns 422. Historical offsets with seconds are returned in UTC,
so JSON serialization does not lose offset precision. The server environment must provide IANA time zone data.

For each nutrient:

- `target`: sum of the daily goals active immediately before each local day's exclusive end.
  A goal created or changed during a day applies to that entire day; a change at midnight applies
  to the new day. Deletion during a day makes that day uncovered unless a goal is recreated.
  A DST transition does not change a day's weighting.
- `consumed`: total saved nutrients from the user's diary on covered days only, independent of
  pagination. Use nutrition analytics for consumption across uncovered days as well.
- `remaining`: target minus consumed; may be negative.
- `percentage`: consumed divided by target, multiplied by 100; may exceed 100.
  A zero target produces JSON `null` instead of a percentage.

A covered period with no diary entries returns zero consumption. Decimal values are serialized as strings without a
guaranteed fixed scale or explicit percentage rounding.

One SQL statement reads historical goals and diary totals for the authenticated user.
Periods without any covered days return 404. Historical days before the first known goal or
in deletion gaps are not assigned a later goal.

### Errors

- `401 Unauthorized`: missing or invalid access token.
- `404 Not Found`: no current goal exists (GET, DELETE) or no goal covers the requested period (progress).
- `422 Unprocessable Content`: invalid goal data, date, period, or time zone, including skipped calendar days.
- Successful responses and handled validation and not-found errors include `Cache-Control: no-store`.

## Testing

MacroTrack uses pytest and FastAPI's TestClient.

### 1. Create the Test Database

The test suite is configured to connect to a separate database named `macrotrack_test`.

With the example environment configuration from the setup section, create it using:

```bash
docker compose exec db psql -U macrotrack -d macrotrack -c "CREATE DATABASE macrotrack_test;"
```

If your local configuration differs, replace the value after `-U` with `POSTGRES_USER` and the value
after `-d` with your existing `POSTGRES_DB` (database name). Start PostgreSQL and Redis before running
the integration tests.

This database needs to be created only once for a given PostgreSQL data volume.

### 2. Apply Migrations to the Test Database

```bash
POSTGRES_DB=macrotrack_test uv run --locked --env-file .env alembic upgrade head
```

This applies the schema migrations to the test database instead of the main application database.

### 3. Run Tests

```bash
uv run --locked --env-file .env pytest -v tests/
```

The test suite includes unit, schema, service, API, and integration tests. Authentication tests cover
registration, credential validation, JWT claims and expiry, refresh-cookie rotation and revocation, CSRF,
logout, concurrent refresh/logout in both transaction orderings, delayed refresh responses, and Redis rate limiting (including service failure). Configuration and
database infrastructure tests cover validated settings and the session factories. Session cleanup tests cover retention boundaries,
cascading deletion, preserved replay evidence, bounded transactions, skipped row locks, and CLI retries. Timestamp tests cover
explicit offsets, UTC normalization, invalid boundaries, and daylight saving transitions.

Ordinary API tests stub authentication counters for isolation; dedicated Redis integration tests use database 15.
Do not point tests at a shared Redis instance where database 15 contains valuable data.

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
with independent PostgreSQL sessions. Product tests cover CRUD, administrator authorization, name and brand normalization, duplicate detection,
referenced-product deletion, validation, pagination, and ranked catalog search.

Nutrition goal tests cover database constraints, schema validation, atomic upsert, ownership, deletion,
and API authorization. Progress tests cover decimal calculations, zero targets, exceeded goals,
empty days, calendar boundaries, DST transitions, invalid dates and time zones, and end-to-end
integration with the food diary and goal endpoints.

Health tests cover liveness without dependency access, readiness success and all failure combinations,
concurrent probes, timeouts, sanitized errors, and successful probes against the isolated PostgreSQL
and Redis test resources.

Observability tests cover server-generated IDs, JSON records, route templates, secret exclusion,
handled and unhandled errors, streaming failures, cancellations, concurrent context isolation,
metrics access control, fixed histogram buckets, and thread-safe counters.

### 4. Run static checks

```bash
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy .
```

Ruff checks lint rules and formatting defined in `pyproject.toml`; mypy performs strict static type
checking of the entire repository, including application code, tests and Alembic migrations.
The default `mypy` target also includes these three directories. Annotate parameters and return types
for all functions, methods, helpers and fixtures. Test functions return `None`; generator fixtures
use an appropriate `Iterator[T]` or `Generator[T, None, None]` return type. Prefer precise types
and runtime narrowing over unnecessary `Any`, casts or `# type: ignore`.
To fix formatting locally, run `uv run --locked ruff format .` and review its changes. The `--locked` flag rejects an outdated lockfile rather than silently updating it.

## Continuous Integration

MacroTrack uses GitHub Actions to automatically validate code changes.

Workflow configuration:

```text
.github/workflows/ci.yml
```

The workflow runs on pull requests targeting `main` and on pushes to `main` (including merges).
Concurrent runs for the same ref cancel older runs; different pull requests and `main` have independent
concurrency groups. The job has a 15-minute timeout.

### CI pipeline

1. Check out the repository with read-only contents permission and without persisting Git credentials.
2. Install uv and Python 3.14.
3. Synchronize dependencies with `uv sync --locked`.
4. Run Ruff linting, Ruff formatting validation (`ruff format --diff .`), and strict mypy over the entire repository.
5. Create `macrotrack_test` in the isolated PostgreSQL 18 service; Redis 8 is also started with a health check.
6. Apply Alembic migrations to the test database from scratch.
7. Run `alembic check` against `macrotrack_test` to detect pending autogenerated operations.
8. Run the full pytest suite against the migrated database and test Redis resources.

All Python tool commands in CI use `uv run --locked`. The formatting step reports any required changes
as a diff and fails without rewriting the repository. CI uses disposable test services and test-only
credentials; it does not use production secrets or deploy the application.

Any failed check, migration, or test fails the `test` job. Review the job logs and run the local checks
above before merging. To enforce this policy on GitHub, configure a branch protection rule or ruleset
for `main` that requires the CI `test` check; the workflow itself does not enforce merge protection.

## Dependency Audit

MacroTrack audits its locked Python dependencies using uv's built-in security
scanner. Run from the project root with uv 0.13.15 (the version pinned in the
audit workflow; the command is still experimental):

```bash
uv audit --locked
```

The scanner queries the OSV vulnerability service for known advisories affecting
the versions in `uv.lock`. It includes direct and transitive Python dependencies,
including development dependencies. `--locked` is intentional: an audit must
check the committed versions, not silently resolve a new set. No additional
audit package, database connection, application secrets, or running API is needed.
Internet access to the advisory service is required. To inspect a structured
report, use `uv audit --locked --output-format json` (the JSON schema is experimental).

The separate `Dependency audit / audit` GitHub Actions check
(`.github/workflows/dependency-audit.yml`) runs on PRs to `main`, pushes to
`main`, daily at 03:17 UTC, and on manual dispatch. It fails on a vulnerable
dependency or an unsuccessful scan; findings are not automatically ignored.
Scheduled scans catch newly published advisories even when the repository has
not changed. Require the `audit` check as well as the existing CI `test` check
in the repository's branch protection rules if merge blocking is desired.

`.github/dependabot.yml` enables weekly version-update pull requests for the
uv lockfile (including indirect dependencies) and GitHub Actions. Review each
update and its CI results before merging. Dependabot does not automatically merge
changes; repository-level Dependabot alerts/security updates can be enabled
separately in GitHub's security settings.

When an advisory is reported:

1. Read the advisory and determine which locked package is affected.
2. Upgrade to a fixed release, preferably with `uv lock --upgrade-package PACKAGE`
   (adjust the declared version range in `pyproject.toml` if necessary).
3. Review the lockfile diff, rerun `uv audit --locked` and run the full CI checks.
4. If no fix is available, document the risk and mitigation before considering
   a time-limited, explicitly reviewed exception. Do not bypass the check to
   obtain a green build.

The initial audit checked 84 third-party locked packages on December 17, 2026
and reported no known vulnerabilities or adverse package statuses. The advisory
database changes over time; a passing audit is not a guarantee of security.
The scanner does not replace a source-code review or scan operating-system
packages, database/Redis container images, or GitHub Actions internals. Those
components need separate review/scanning before production deployment. Update
the pinned uv version deliberately and revalidate the audit command when updating.

## Load Testing

Run realistic concurrent HTTP user journeys on a disposable PostgreSQL/Redis
stack, with no access to the ordinary application database. The benchmark
reports throughput, latency percentiles, failures and sampled API CPU/memory
for 10, 50, 100, 250 and 500 virtual users. See the
[load-testing guide](docs/load-testing.md) for commands, isolation guarantees,
report interpretation and the dedicated GitHub Actions workflow.

## Development Workflow

The project follows a feature-branch development approach.

A typical workflow is:

1. Create a new branch from `main`.
2. Implement the feature.
3. Run local lint, format, type, and test checks using the locked environment.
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
- [x] Redis rate limiting for registration, login and refresh
- [x] Authenticated user profile endpoint
- [x] Personal favorite products
- [x] User-specific nutrition authorization
- [x] Personal calorie and macronutrient goals

**Phase 3 — Food Diary**

- [x] Meal categories and grouped nutrient totals
- [x] Atomic entry, meal and day copying
- [x] Historical product names and nutrition snapshots in diary entries
- [x] Food entries with quantities in grams
- [x] Daily calorie and macronutrient totals
- [x] Paginated diary history
- [x] Daily nutritional progress against personal goals
- [x] Weekly and monthly nutritional progress
- [x] Goal history and historical progress
- [x] Personal recipes, ingredient lists and portion calculations
- [x] Recipe portions in diary with historical snapshots
- [x] Daily nutrition analytics with period totals and averages

**Phase 4 — Future Improvements**

- [ ] Product submission and administrator approval
- [x] Product name and brand search and pagination
- [x] Transaction-based database test isolation
- [x] Centralized, validated application configuration and `.env.example`
- [x] Shared database session factory for application and test sessions
- [x] Consistent timezone-aware timestamp validation and UTC normalization
- [x] CI formatting gate, locked execution, timeout, and obsolete-run cancellation
- [x] Document architecture, configuration, testing and CI
- [ ] Further security hardening and test coverage as features evolve
- [ ] Deployment

## Project Status

**Status: Active development — MVP**

The backend supports the product catalog, user registration, access and refresh tokens, authentication rate limiting,
favorites, personal recipes, food diary CRUD, nutrition analytics, personal daily goals, and daily, weekly, and monthly progress tracking.
Historical goals and deployment are upcoming.

## Author

**Valeriy Tuhashvili**

GitHub: [VTuhashvili98-lab](https://github.com/VTuhashvili98-lab)

---

*MacroTrack is a backend portfolio project developed to practice production-oriented Python development, API design,
database management, testing, and CI/CD.*
