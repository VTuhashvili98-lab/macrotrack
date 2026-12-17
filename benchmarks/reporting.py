from collections import Counter, defaultdict
from dataclasses import dataclass
from itertools import islice
from math import ceil

MAX_ERROR_SAMPLES = 20


@dataclass(frozen=True)
class Observation:
    endpoint: str
    duration_ms: float
    status: str
    success: bool
    transport_error: str | None = None
    failed_at_utc: str | None = None


@dataclass(frozen=True)
class ProcessSample:
    cpu_percent: float
    rss_mib: float


@dataclass(frozen=True)
class RequestStats:
    requests: int
    failures: int
    error_rate_percent: float
    rps: float
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None
    statuses: dict[str, int]
    transport_errors: dict[str, int]


def summarize(observations: list[Observation], elapsed: float) -> RequestStats:
    """Nearest-rank percentiles include failed requests, not just successful ones."""
    durations = sorted(item.duration_ms for item in observations)
    count = len(durations)
    failures = sum(not item.success for item in observations)

    def percentile(fraction: float) -> float | None:
        return round(durations[ceil(count * fraction) - 1], 2) if count else None

    return RequestStats(
        requests=count,
        failures=failures,
        error_rate_percent=round(100 * failures / count, 4) if count else 0.0,
        rps=round(count / elapsed, 2) if elapsed > 0 else 0.0,
        p50_ms=percentile(0.5),
        p95_ms=percentile(0.95),
        p99_ms=percentile(0.99),
        statuses=dict(sorted(Counter(item.status for item in observations).items())),
        transport_errors=dict(
            Counter(
                item.transport_error
                for item in observations
                if item.transport_error is not None
            )
        ),
    )


@dataclass(frozen=True)
class StageReport:
    users: int
    elapsed_seconds: float
    total: RequestStats
    endpoints: dict[str, RequestStats]
    cpu_peak_percent: float | None
    rss_peak_mib: float | None
    transport_error_samples: list[Observation]
    recovery: bool = False


def stage_report(
    users: int,
    elapsed: float,
    observations: list[Observation],
    samples: list[ProcessSample],
) -> StageReport:
    grouped: dict[str, list[Observation]] = defaultdict(list)
    for observation in observations:
        grouped[observation.endpoint].append(observation)
    return StageReport(
        users=users,
        elapsed_seconds=round(elapsed, 3),
        total=summarize(observations, elapsed),
        endpoints={
            endpoint: summarize(items, elapsed)
            for endpoint, items in sorted(grouped.items())
        },
        cpu_peak_percent=max((s.cpu_percent for s in samples), default=None),
        rss_peak_mib=max((s.rss_mib for s in samples), default=None),
        transport_error_samples=list(
            islice(
                (item for item in observations if item.transport_error is not None),
                MAX_ERROR_SAMPLES,
            )
        ),
    )


def markdown_report(setup: RequestStats, reports: list[StageReport]) -> str:
    def display(value: float | None) -> str:
        return "-" if value is None else f"{value:.2f}"

    lines = [
        "# MacroTrack load test",
        "",
        "Synthetic data; one API worker. Latency includes failed requests.",
        "",
        f"Setup: {setup.requests} requests, {setup.failures} failures "
        "(not included in the measured stages).",
        "",
        "| Users | Seconds | Requests | RPS | Errors | Error % | p50 ms | p95 ms | p99 ms | API CPU peak % | API RSS peak MiB |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for report in reports:
        stats = report.total
        label = f"{report.users} (recovery)" if report.recovery else str(report.users)
        lines.append(
            f"| {label} | {report.elapsed_seconds:.2f} | {stats.requests} "
            f"| {stats.rps:.2f} | {stats.failures} | {stats.error_rate_percent:.2f} "
            f"| {display(stats.p50_ms)} | {display(stats.p95_ms)} "
            f"| {display(stats.p99_ms)} | {display(report.cpu_peak_percent)} "
            f"| {display(report.rss_peak_mib)} |"
        )
    if any(report.total.transport_errors for report in reports):
        lines.extend(["", "## Transport errors", ""])
        for report in reports:
            label = "recovery" if report.recovery else f"{report.users} users"
            for endpoint, result in report.endpoints.items():
                for reason, count in result.transport_errors.items():
                    lines.append(f"- {label}, `{endpoint}` — {count} × `{reason}`")
    return "\n".join(lines) + "\n"
