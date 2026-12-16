from unittest.mock import Mock

import pytest
from sqlalchemy.orm import Session

from macrotrack.database import write_transaction


@pytest.mark.parametrize("failure", ["body", "commit", None])
def test_write_boundary(failure: str | None) -> None:
    session = Mock(spec=Session)
    if failure == "commit":
        session.commit.side_effect = RuntimeError("commit")
    if failure:
        with pytest.raises(RuntimeError, match=failure):
            with write_transaction(session):
                if failure == "body":
                    raise RuntimeError("body")
        session.rollback.assert_called_once_with()
    else:
        with write_transaction(session):
            pass
        session.rollback.assert_not_called()
    assert session.commit.call_count == int(failure != "body")


def test_diary_lock_failure_rolls_back() -> None:
    from macrotrack.services.food_entries import delete_food_entry

    session = Mock(spec=Session)
    session.scalar.side_effect = RuntimeError("lock timeout")
    with pytest.raises(RuntimeError, match="lock timeout"):
        delete_food_entry(session, 1, 1)
    session.rollback.assert_called_once_with()
    session.commit.assert_not_called()
