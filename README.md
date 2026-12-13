# MacroTrack

**MacroTrack** is a RESTful API for nutrition and macronutrient tracking, built with Python and FastAPI.

The project is designed to help users monitor their daily calorie intake and macronutrients: protein, fat, and
carbohydrates.

MacroTrack is currently under active development. The implemented modules include a product catalog that stores
nutritional information per 100 grams of food, user registration, and token-based authentication.
Personal nutrition goals and food diary features are not yet available.

The project also serves as a practical backend development portfolio project, focusing on API design, relational
databases, database migrations, automated testing, and continuous integration.

## Tech Stack

| Technology     | Purpose                                       |
|----------------|-----------------------------------------------|
| Python 3.14    | Main programming language                     |
| FastAPI        | REST API framework                            |
| Pydantic       | Request validation and response serialization |
| SQLAlchemy     | Object-relational mapping (ORM)               |
| PostgreSQL 18  | Relational database                           |
| Alembic        | Database schema migrations                    |
| Docker Compose | PostgreSQL container management               |
| uv             | Dependency and Python environment management  |
| pytest         | Automated testing                             |
| Ruff           | Code linting                                  |
| GitHub Actions | Continuous integration                        |
| pwdlib / Argon2 | Password hashing                              |

## Features

### Implemented

**Product Catalog**

- Create products with nutritional information.
- Retrieve all products.
- Retrieve an individual product by ID.
- Partially update an existing product.
- Delete products.
- Store nutritional values per 100 grams.
- Support an optional product brand.
- Enforce unique product names.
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

**Database Management**

- PostgreSQL persistence using SQLAlchemy.
- Database schema versioning with Alembic.
- Database initialization through migrations.

**Code Quality and Testing**

- Automated tests with pytest and FastAPI TestClient.
- A separate PostgreSQL database for testing with per-test transaction rollback and SQLAlchemy savepoints.
- Tests for registration service logic, HTTP responses, password hashing, and schema validation.
- Ruff linting.
- GitHub Actions CI for Pull Requests targeting `main`.

### Planned

- Refresh-token family management and absolute session expiry.
- Personal nutrition goals.
- Daily food diary.
- Meals and food entries.
- Automatic calorie and macronutrient calculations.
- Daily nutritional progress tracking.
- Product submission requests with administrator review.

These features are planned and are not part of the current API.

## Project Structure

```text
macrotrack/
├── .github/
│   └── workflows/
│       └── ci.yml
├── migrations/
├── src/
│   └── macrotrack/
│       ├── models/
│       │   ├── base.py
│       │   ├── product.py
│       │   └── user.py
│       ├── schemas/
│       │   ├── product.py
│       │   └── user.py
│       ├── services/
│       │   └── users.py
│       ├── auth.py
│       ├── database.py
│       ├── main.py
│       └── security.py
├── tests/
│   ├── conftest.py
│   ├── test_product.py
│   ├── test_security.py
│   ├── test_users_api.py
│   ├── test_users_schema.py
│   └── test_users_service.py
├── .gitignore
├── .python-version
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

Create a `.env` file in the project root:

```env
POSTGRES_USER=macrotrack
POSTGRES_PASSWORD=change_me_locally
POSTGRES_DB=macrotrack
ADMIN_API_KEY=replace_with_a_long_random_secret
JWT_SECRET_KEY=replace_with_a_random_secret_of_at_least_32_bytes
```

Replace the example credentials and keys with your own local values. Generate a strong JWT signing secret (for example, with `openssl rand -hex 32`).

The `.env` file is excluded from version control and must not be committed to Git.

### 4. Start PostgreSQL

Start the database container:

```bash
docker compose up -d
```

The database is configured to listen on:

```text
127.0.0.1:5432
```

The Docker Compose configuration uses PostgreSQL 18 and a persistent Docker volume.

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
| GET    | `/products`              | Retrieve all products    | Public |
| GET    | `/products/{product_id}` | Retrieve a product by ID | Public |
| POST   | `/products`              | Create a product         | Admin  |
| PATCH  | `/products/{product_id}` | Update a product         | Admin  |
| DELETE | `/products/{product_id}` | Delete a product         | Admin  |

### Product Data

Each product contains the following fields:

| Field      | Type           | Description                      |
|------------|----------------|----------------------------------|
| `id`       | Integer        | Unique product identifier        |
| `name`     | String         | Unique product name              |
| `brand`    | String or null | Optional brand                   |
| `calories` | Decimal        | Kilocalories per 100 g           |
| `protein`  | Decimal        | Protein in grams per 100 g       |
| `fat`      | Decimal        | Fat in grams per 100 g           |
| `carbs`    | Decimal        | Carbohydrates in grams per 100 g |

All nutritional values must be non-negative.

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
GET /products
```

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

Public GET endpoints do not require authentication.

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
a 30-day lifetime. The database stores only its SHA-256 hash. Each successful refresh revokes the old token and
issues a new one in a single transaction. Access tokens expire after 15 minutes; refresh expiry slides by 30 days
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
until expiry (up to 15 minutes). See [security review](docs/security-review.md) for deployment limitations.

Absolute session expiry and refresh-token family reuse detection are not yet implemented.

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

The test configuration overrides FastAPI's database dependency to use `macrotrack_test`. Each test uses a
transaction-scoped database connection and SQLAlchemy sessions with `join_transaction_mode="create_savepoint"`.
The outer transaction is rolled back after each test, isolating the test's database changes even when application
code calls `session.commit()`.

Expanded product CRUD integration tests and additional invalid-input API tests remain future improvements.

### 4. Run Ruff

```bash
uv run ruff check .
```

Ruff checks the code against the linting rules defined in `pyproject.toml`.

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
5. Run Ruff.
6. Start an isolated PostgreSQL 18 service.
7. Create the test database.
8. Apply Alembic migrations.
9. Run pytest.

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
- [ ] Expanded integration test coverage

**Phase 2 — User and Nutrition Management**

- [x] User model, registration service, and `POST /users` endpoint
- [x] Password hashing and registration validation
- [x] User login and token-based authentication
- [x] Authenticated user profile endpoint
- [ ] User-specific nutrition authorization
- [ ] Personal calorie and macronutrient goals

**Phase 3 — Food Diary**

- [ ] Meals
- [ ] Food entries with quantities in grams
- [ ] Daily calorie and macronutrient totals
- [ ] Nutritional progress against personal goals

**Phase 4 — Future Improvements**

- [ ] Product submission and administrator approval
- [ ] Product search and filtering
- [x] Transaction-based database test isolation
- [ ] Expanded test coverage
- [ ] Additional documentation
- [ ] Deployment

## Project Status

**Status: Active development — MVP**

The product catalog API, user registration, token-based authentication, and CI pipeline are implemented on the active
development branch. User-facing nutrition tracking is not yet available.

## Author

**Valeriy Tuhashvili**

GitHub: [VTuhashvili98-lab](https://github.com/VTuhashvili98-lab)

---

*MacroTrack is a backend portfolio project developed to practice production-oriented Python development, API design,
database management, testing, and CI/CD.*
