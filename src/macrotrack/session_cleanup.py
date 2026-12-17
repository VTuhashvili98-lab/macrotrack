"""One-shot or periodic cleanup of completed authentication sessions."""

import argparse
import logging
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from time import sleep

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from macrotrack.config import CleanupSettings
from macrotrack.database import SessionFactory, write_transaction
from macrotrack.services.session_cleanup import delete_finished_sessions

logger = logging.getLogger(__name__)


def run_cleanup(
    session_factory: sessionmaker[Session], settings: CleanupSettings
) -> int:
    """Drain eligible families in short, separately committed transactions."""
    cutoff = datetime.now(timezone.utc) - timedelta(
        days=settings.auth_session_retention_days
    )
    total = 0
    batch_size = settings.auth_cleanup_batch_size
    while True:
        with session_factory() as session, write_transaction(session):
            count = delete_finished_sessions(
                session, cutoff=cutoff, batch_size=batch_size
            )
        total += count
        if count < batch_size:
            return total


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--watch",
        action="store_true",
        help="Run immediately and repeat at AUTH_CLEANUP_INTERVAL_SECONDS",
    )
    args = parser.parse_args(argv)
    settings = CleanupSettings()
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )

    try:
        while True:
            try:
                deleted = run_cleanup(SessionFactory, settings)
            except SQLAlchemyError as exc:
                # Do not print database URLs, query parameters, or token data.
                logger.error("Auth session cleanup failed: %s", type(exc).__name__)
                if not args.watch:
                    return 1
            else:
                logger.info("Deleted %d finished authentication sessions", deleted)
                if not args.watch:
                    return 0
            sleep(settings.auth_cleanup_interval_seconds)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
