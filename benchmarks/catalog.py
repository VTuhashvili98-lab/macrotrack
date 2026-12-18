"""Measure warm catalog service calls with the configured PostgreSQL database."""

import json
from statistics import median, quantiles
from time import perf_counter

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from macrotrack.database import SessionFactory
from macrotrack.models.product import Product
from macrotrack.services.products import list_products


def measure(
    session: Session, *, search: str | None = None, offset: int = 0
) -> dict[str, float]:
    durations: list[float] = []
    for i in range(55):
        start = perf_counter()
        page = list_products(session, search=search, offset=offset, limit=20)
        if i >= 5:
            durations.append((perf_counter() - start) * 1000)
    return {
        "rows": len(page),
        "median_ms": round(median(durations), 2),
        "p95_ms": round(quantiles(durations, n=100, method="inclusive")[94], 2),
    }


def benchmark(session: Session) -> dict[str, object]:
    total = session.scalar(select(func.count()).select_from(Product)) or 0
    return {
        "products": total,
        "first_page": measure(session),
        "last_page": measure(session, offset=max(0, total - 20)),
        "name_rice": measure(session, search="рис"),
        "brand_maxler": measure(session, search="Maxler"),
        "no_match": measure(session, search="macrotrack-no-match-7d2e"),
    }


if __name__ == "__main__":
    with SessionFactory() as session:
        print(json.dumps(benchmark(session), indent=2))
