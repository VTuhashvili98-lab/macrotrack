from threading import Lock
from typing import Literal

Outcome = Literal["completed", "error", "aborted"]

# Fixed labels and buckets, independent of user input and the number of requests.
_STATUS_CLASSES = ("1xx", "2xx", "3xx", "4xx", "5xx", "none")
_DURATION_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)


def _status_class(status_code: int | None) -> str:
    if status_code is not None and 100 <= status_code <= 599:
        return f"{status_code // 100}xx"
    return "none"


class HttpMetrics:
    """Bounded, thread-safe counters and a cumulative latency histogram."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._requests = dict.fromkeys(_STATUS_CLASSES, 0)
        self._durations = [0] * len(_DURATION_BUCKETS)
        self._duration_sum = 0.0
        self._count = 0
        self._server_errors = 0
        self._exceptions = 0
        self._aborted = 0
        self._in_flight = 0

    def start(self) -> None:
        with self._lock:
            self._in_flight += 1

    def finish(
        self, *, status_code: int | None, duration: float, outcome: Outcome
    ) -> None:
        with self._lock:
            self._in_flight -= 1
            status_class = _status_class(status_code)
            self._requests[status_class] += 1
            self._count += 1
            self._duration_sum += duration
            for index, bound in enumerate(_DURATION_BUCKETS):
                if duration <= bound:
                    self._durations[index] += 1
            if status_class == "5xx" or outcome == "error":
                self._server_errors += 1
            if outcome == "error":
                self._exceptions += 1
            if outcome == "aborted":
                self._aborted += 1

    def render(self) -> str:
        """Render one internally consistent Prometheus text snapshot."""
        with self._lock:
            lines = [
                "# HELP macrotrack_http_requests_total Finished HTTP requests by response status class.",
                "# TYPE macrotrack_http_requests_total counter",
                *(
                    f'macrotrack_http_requests_total{{status_class="{label}"}} {count}'
                    for label, count in self._requests.items()
                ),
                "# HELP macrotrack_http_server_errors_total Requests with 5xx or an unhandled exception.",
                "# TYPE macrotrack_http_server_errors_total counter",
                f"macrotrack_http_server_errors_total {self._server_errors}",
                "# HELP macrotrack_http_exceptions_total Requests with an unhandled exception.",
                "# TYPE macrotrack_http_exceptions_total counter",
                f"macrotrack_http_exceptions_total {self._exceptions}",
                "# HELP macrotrack_http_aborted_total Incomplete or cancelled requests without an unhandled exception.",
                "# TYPE macrotrack_http_aborted_total counter",
                f"macrotrack_http_aborted_total {self._aborted}",
                "# HELP macrotrack_http_in_flight Current HTTP requests being handled.",
                "# TYPE macrotrack_http_in_flight gauge",
                f"macrotrack_http_in_flight {self._in_flight}",
                "# HELP macrotrack_http_request_duration_seconds Time handling each HTTP request in seconds.",
                "# TYPE macrotrack_http_request_duration_seconds histogram",
                *(
                    f'macrotrack_http_request_duration_seconds_bucket{{le="{bound:g}"}} {count}'
                    for bound, count in zip(
                        _DURATION_BUCKETS, self._durations, strict=True
                    )
                ),
                f'macrotrack_http_request_duration_seconds_bucket{{le="+Inf"}} {self._count}',
                f"macrotrack_http_request_duration_seconds_count {self._count}",
                f"macrotrack_http_request_duration_seconds_sum {self._duration_sum}",
            ]
        return "\n".join(lines) + "\n"
