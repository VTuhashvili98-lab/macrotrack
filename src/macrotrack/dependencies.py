from typing import Annotated

from fastapi import Depends
from sqlalchemy.orm import Session

from macrotrack.auth import get_current_user
from macrotrack.database import get_session
from macrotrack.models.user import User

CurrentUser = Annotated[User, Depends(get_current_user)]
DatabaseSession = Annotated[Session, Depends(get_session)]
