from typing import Annotated

from fastapi import Depends, Path, Response
from sqlalchemy.orm import Session

from macrotrack.auth import (
    get_current_user,
    get_optional_refresh_token_from_cookie,
    get_refresh_token_from_cookie,
    require_admin,
    require_csrf_header,
    require_login_rate_limit,
    require_refresh_rate_limit,
    require_registration_rate_limit,
)
from macrotrack.config import MAX_INT32
from macrotrack.database import get_session
from macrotrack.models.user import User

PathId = Annotated[int, Path(ge=1, le=MAX_INT32)]

# Dependencies whose return values are used by endpoints.
CurrentUser = Annotated[User, Depends(get_current_user)]
DatabaseSession = Annotated[Session, Depends(get_session)]
RefreshTokenCookie = Annotated[str, Depends(get_refresh_token_from_cookie)]
OptionalRefreshTokenCookie = Annotated[
    str | None, Depends(get_optional_refresh_token_from_cookie)
]


def prevent_caching(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


# Dependencies executed for their checks or side effects.
admin_required = Depends(require_admin)
csrf_required = Depends(require_csrf_header)
login_rate_limit = Depends(require_login_rate_limit)
registration_rate_limit = Depends(require_registration_rate_limit)
refresh_rate_limit = Depends(require_refresh_rate_limit)
no_store = Depends(prevent_caching)
