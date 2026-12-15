from fastapi import APIRouter
from sqlalchemy import text

from macrotrack.dependencies import DatabaseSession

router = APIRouter(tags=["Health"])


@router.get("/health")
def health_check(
    session: DatabaseSession,
) -> dict[str, str]:
    session.execute(text("SELECT 1"))
    return {"status": "ok"}
