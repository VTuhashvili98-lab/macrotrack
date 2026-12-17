# Load testing

The benchmark exercises the real FastAPI application over HTTP, backed by
PostgreSQL and Redis. It measures concurrent users rather than mocking API
handlers or database queries. It is intended for controlled capacity exploration,
not a production SLA or a DDoS test.

## Run locally

From the repository root on macOS or Linux, with uv and Docker running:

```bash
docker compose -f compose.load.yaml up -d --wait
uv run python -m benchmarks.load_test --levels 10,50,100,250,500 --seconds 10
docker compose -f compose.load.yaml down -v
```

The last command deletes **only the dedicated load-test stack and its volume**;
it does not delete the application's regular or integration-test database.
Reports stay on disk. Never run the benchmark against real user data.

The runner uses fixed loopback ports (PostgreSQL 55432, Redis 56379), the
`macrotrack_load` database and role, and an ephemeral loopback API port. It
refuses a database containing existing application tables or Redis containing
existing keys. It applies the existing Alembic migrations and starts its own
single-worker Uvicorn process with generated JWT/admin secrets. Application
database credentials are not inherited. The benchmark uses a local HTTP cookie
and increased rate-limit thresholds for the isolated process only; normal
application security settings are unchanged.

For a quick smoke run, use `--levels 1,5 --seconds 2`. For longer measurements,
use e.g. `--levels 10,50,100 --seconds 60`. Levels must increase from 1 to 500;
each stage lasts 1–120 seconds and uses a 0.25-second pause between user
journeys by default (`--think-time` changes this). To repeat a run, remove the
dedicated stack with the cleanup command above, start it again, and select
a fresh output directory with `--output-dir load-results/run-2`. The runner
refuses to overwrite prior output.

## Scenario

Before timing starts, create 20 synthetic products, register and log in the
maximum requested number of unique users, set a nutrition goal for each,
and record one diary entry per day for seven days. Setup durations are reported
separately, including registration and login. Every virtual user has its own
HTTP client, access token and refresh-cookie jar.

During each stage, active users repeatedly:

1. Search for products.
2. Add a portion to their food diary.
3. Retrieve their diary.
4. Retrieve nutrient totals.
5. Retrieve weekly goal progress.
6. Retrieve seven-day nutrition analytics.
7. Delete the newly created entry.
8. Refresh their tokens every five completed journeys.

Stages reuse the same users and test data; requests already in flight at the
deadline are allowed to finish. Interrupted journeys may leave synthetic
entries, which remain isolated. No production endpoint or credential is
required. The workload deliberately does not measure concurrent password
hashing during steady-state activity; setup uses four concurrent users.

## Reports and interpretation

- `load-results/report.md`: stage summary with requests, requests per second
  (RPS), failures, error percentage, p50/p95/p99 response latency, and sampled
  API process CPU and resident memory.
- `report.json`: the same data plus per-endpoint statistics, HTTP status and
  transport-error counts, setup statistics and environment metadata.
- `metrics-setup.txt` and `metrics-<users>.txt`: cumulative snapshots of
  the existing authenticated application metrics.
- `server.log`: application logs from this synthetic run.

p95 is the nearest-rank latency at or below which approximately 95% of sampled
requests finished; failures are included. RPS uses actual stage duration,
including in-flight completion. CPU is the peak of once-per-second `ps`
samples (platform-dependent process CPU average, potentially above 100%
on multiple cores); RSS is sampled resident memory of the API process only,
not PostgreSQL, Redis or the load generator.

By default, setup and the first stage must succeed without errors, and all
stages must issue requests. Later-stage errors are recorded as findings; use
`--fail-on-errors` to make any error fail a run. No arbitrary latency threshold
is imposed yet: establish a repeatable baseline on representative infrastructure
before choosing performance targets. Compare throughput, tail latency and errors
together; throughput leveling off while p95 and error rates rise indicates
possible saturation. A 500-user stage does not mean 500 requests per second.

The API and generator share a machine (one Uvicorn worker); synthetic fixtures
are small, stages are short, and no Internet/TLS/network latency is modeled.
These results are a baseline, not a guarantee of production capacity.

## GitHub Actions

The separate **Load test / benchmark** workflow runs when the benchmark files
change in a PR, and can be started manually from the Actions tab after merging.
It provisions fresh PostgreSQL and Redis services, applies migrations, runs
the five-stage benchmark, posts the table in the job summary and uploads
the reports/logs as the `macrotrack-load-results` artifact (seven-day retention).
It does not use repository secrets or require a developer laptop. The existing
Ruff, mypy, Alembic, pytest and dependency-audit workflows remain independent.
