from sqlalchemy import Index, String, func
from sqlalchemy.orm import Mapped, mapped_column

from macrotrack.models.base import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)

    username: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
    )

    password_hash: Mapped[str] = mapped_column(nullable=False)

    __table_args__ = (
        Index(
            "uq_users_username_lower",
            func.lower(username),
            unique=True,
        ),
    )
