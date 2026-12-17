# Load testing

The benchmark exercises the real FastAPI application over HTTP, backed by
PostgreSQL and Redis. It measures concurrent users rather than mocking API
handlers or database queries. It is intended for controlled capacity exploration,
not a production SLA or a DDoS test.

## Run locally

From the repository root on macOS or Linux, with uv and Docker running:

```bash
docker compose -f compose.load.yaml up -d --wait
uv run python -m benchmarks.load_test --levels 10,50,100,250,500 --seconds 10 --recovery --fail-on-errors --output-dir "load-results/run-$(date +%Y%m%d-%H%M%S)"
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

With `--recovery`, the runner repeats the first level after the highest level,
using the same API process, clients, data, pacing and duration. This extra
stage has its own row, JSON `recovery` flag and `metrics-recovery.txt`. A
failure in this stage fails the run even outside strict mode. The normal
metrics request still runs between stages.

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
stages must issue requests. Higher-stage errors are recorded as findings; use
`--fail-on-errors` to make any error fail a run. No arbitrary latency threshold
is imposed yet: establish a repeatable baseline on representative infrastructure
before choosing performance targets. Compare throughput, tail latency and errors
together; throughput leveling off while p95 and error rates rise indicates
possible saturation. A 500-user stage does not mean 500 requests per second.

The API and generator share a machine (one Uvicorn worker); synthetic fixtures
are small, stages are short, and no Internet/TLS/network latency is modeled.
These results are a baseline, not a guarantee of production capacity.

## Diagnosing transport failures

`statuses.transport_error` counts HTTPX request errors and detected asyncio descriptor conflicts. Inspect
`transport_errors` on a stage total or endpoint in `report.json` for counts
by exception type and optional OS code. For example, `ConnectError:ECONNRESET`
indicates a reset during connection establishment. A `PoolTimeout` concerns
the HTTP client pool, whereas `ReadTimeout` means the client timed out
waiting for data. Neither identifies a SQLAlchemy error by itself. `AsyncioDescriptorConflict`
marks a generator-side socket descriptor already held by an asyncio
transport. It counts as a failure. Unrelated runtime errors still propagate.

`report.md` groups these counts by stage and endpoint. The console and
`transport_error_samples` include the first 20 failures per stage with UTC
completion time, method and route label, reason and elapsed milliseconds.
Raw exception text, tokens, headers, request bodies and query parameters
are excluded. Compare the timestamps with `server.log`. A missing request
can be a connection failure before the ASGI application sees it. Counters
include every failure even after the sample limit. There are no retries.

Each virtual user has a separate client and sends one request at a time.
HTTPX permits one connection per client with a 10 s timeout per operation.
The client and server keep idle connections for 5 s. Uvicorn uses one
worker and requests a listen backlog of 2048. The operating system can
impose a lower effective limit. Starting many previously idle users can
create a burst of TCP handshakes at the first product search.

### Isolate connection establishment

Run `uv run python -m benchmarks.connection_probe` on the same machine.
It starts its own loopback Uvicorn process without querying PostgreSQL or
Redis. Three rounds compare the following requests to `GET /health/live`
at 10, 50, 100, 250, 500 and back to 10 clients. Each client sends one
request per level, with a 0.2 s pause between levels.

- **direct** starts each level immediately, reusing active clients and
  adding new connections as the group grows.
- **prepare** uses a separate group of clients in batches of 25.
- **warm** repeats the same levels with the prepared clients.

The command prints p95, statuses and failure counts for each phase. It exits
with a nonzero status if any measured phase fails. A direct-only reset suggests
pressure during connection establishment. It cannot identify a particular
kernel or server limit. This control does not warm up the main load test.

## GitHub Actions

The separate **Load test / benchmark** workflow runs when a PR changes the benchmark,
the database concurrency tests or the shared session/auth dependency files, and can be started manually from the Actions tab after merging.
It provisions fresh PostgreSQL and Redis services, applies migrations, runs
five stages and a recovery stage with `--fail-on-errors`, posts the table in the job summary and uploads
the reports/logs as the `macrotrack-load-results` artifact (seven-day retention).
It does not use repository secrets or require a developer laptop. The existing
Ruff, mypy, Alembic, pytest and dependency-audit workflows remain independent.

## Why database admission is limited

In the [original run](https://github.com/VTuhashvili98-lab/macrotrack/actions/runs/50053848194),
10 and 50 users had no errors. At 100 users, 100 of 116 requests failed
(p95 10,037 ms). At 250 and 500 every request failed. Even the authenticated
metrics request stopped responding. The server logged checkout timeouts
inside SQLAlchemy's QueuePool during product search.

A separate read-only diagnostic on `7d30cf2` sent 100 simultaneous ASGI
requests to `GET /products` against local test PostgreSQL. The diagnostic
shortened only its own pool timeout to 0.8 s to bound the reproduction.
At 250 ms, all 40 AnyIO worker tokens were busy and 60 calls were waiting.
SQLAlchemy checkout/checkin events showed 15 connections borrowed and zero
returned. All 15 queries had completed. PostgreSQL showed all 15 sessions
`idle in transaction` waiting on the client, with no lock wait. Search
executes one bounded SELECT per request. A new index or an N+1 fix would
not resolve this wait.

A synchronous handler needs a worker to run response validation while a
read transaction still owns a connection. Authentication can likewise
read a user before the handler gets its worker. When every worker waits
for checkout, existing requests cannot reach cleanup, despite FastAPI's
separate limiter for generator exit. The diagnostic yielded 64 HTTP 500s
before the fix and 100 HTTP 200s afterwards, with all 100 checkouts
returned. These are diagnostic counts, separate from the timed HTTP run.

Use the **same** `DatabaseSession` alias throughout the dependency graph.
FastAPI limits that single dependency to 15 concurrent sessions per worker
and event loop. Further requests
wait asynchronously before entering the synchronous session generator.
The slot stays reserved through session close. Function scope releases the
connection before network delivery. Streaming bodies and background jobs
must not use a closed request session. Health and metrics need no session.
The previous pool kept 5 connections and allowed 10 overflow connections.
With admission bounded at 15, simultaneous returns repeatedly discarded
overflow connections. In a three-second diagnostic with 50 concurrent
readers after a 10-reader warmup, the bounded version opened 661 physical
connections. Reusing all 15 slots reduced that count to 5 additional opens.
The maximum remains 15. Connections open lazily, but a busy worker can now
retain 15 idle connections. Budget for this across workers, background jobs
and independent clients. Queueing can still increase latency under sustained
overload.
