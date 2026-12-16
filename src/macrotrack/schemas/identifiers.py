from typing import Annotated

from pydantic import Field

from macrotrack.config import MAX_INT32

BodyId = Annotated[int, Field(strict=True, ge=1, le=MAX_INT32)]
