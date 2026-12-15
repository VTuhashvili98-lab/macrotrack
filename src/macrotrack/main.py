from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Path, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from macrotrack.auth import (
    delete_refresh_cookie,
    get_current_user,
    get_optional_refresh_token_from_cookie,
    get_refresh_token_from_cookie,
    require_admin,
    require_csrf_header,
    require_login_rate_limit,
    set_refresh_cookie,
)
from macrotrack.database import get_session
from macrotrack.models.product import Product
from macrotrack.models.user import User
from macrotrack.routers.food_entries import router as food_entries_router
from macrotrack.schemas.product import ProductCreate, ProductRead, ProductUpdate
from macrotrack.schemas.token import TokenResponse
from macrotrack.schemas.user import UserCreate, UserLogin, UserRead
from macrotrack.services.tokens import (
    issue_refresh_token,
    revoke_refresh_token,
    rotate_refresh_token,
)
from macrotrack.services.users import (
    UsernameAlreadyExistsError,
    authenticate_user,
    register_user,
)
from macrotrack.tokens import create_access_token

ProductId = Annotated[int, Path(ge=1, le=2_147_483_647)]

app = FastAPI()
app.include_router(food_entries_router)


@app.exception_handler(RequestValidationError)
async def handle_validation_error(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    # Do not reflect raw input or exception context containing credentials.
    errors = [
        {"loc": error["loc"], "type": error["type"], "msg": error["msg"]}
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": errors},
        headers={"Cache-Control": "no-store"},
    )


@app.get("/health")
def health_check(
    session: Annotated[Session, Depends(get_session)],
) -> dict[str, str]:
    session.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/products", response_model=list[ProductRead])
def get_products(
    session: Annotated[Session, Depends(get_session)],
) -> list[Product]:
    return list(session.scalars(select(Product)).all())


@app.get("/products/{product_id}", response_model=ProductRead)
def get_product(
    product_id: ProductId,
    session: Annotated[Session, Depends(get_session)],
) -> Product:
    product = session.get(Product, product_id)

    if product is None:
        raise HTTPException(
            status_code=404,
            detail="Product not found",
        )

    return product


@app.post(
    "/products",
    response_model=ProductRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_admin)],
)
def create_product(
    data: ProductCreate,
    session: Annotated[Session, Depends(get_session)],
) -> Product:
    product = Product(**data.model_dump())

    session.add(product)

    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()

        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None,
        )

        if constraint_name == "uq_products_name":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Product name already exists",
            ) from exc

        raise

    session.refresh(product)

    return product


@app.patch(
    "/products/{product_id}",
    response_model=ProductRead,
    dependencies=[Depends(require_admin)],
)
def update_product(
    product_id: ProductId,
    data: ProductUpdate,
    session: Annotated[Session, Depends(get_session)],
) -> Product:
    product = session.get(Product, product_id)

    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )

    update_data = data.model_dump(exclude_unset=True)

    for field_name, value in update_data.items():
        setattr(product, field_name, value)

    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()

        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None,
        )

        if constraint_name == "uq_products_name":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Product name already exists",
            ) from exc

        raise

    session.refresh(product)

    return product


@app.delete(
    "/products/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_admin)],
)
def delete_product(
    product_id: ProductId,
    session: Annotated[Session, Depends(get_session)],
) -> None:
    product = session.get(Product, product_id)

    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product not found",
        )

    session.delete(product)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        constraint_name = getattr(
            getattr(exc.orig, "diag", None),
            "constraint_name",
            None,
        )
        if constraint_name == "food_entries_product_id_fkey":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Product is used in food entries",
            ) from exc
        raise


@app.post(
    "/users",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
)
def create_user(
    user_data: UserCreate,
    session: Annotated[
        Session,
        Depends(get_session),
    ],
) -> User:
    try:
        user = register_user(session=session, user_data=user_data)
        return user
    except UsernameAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already taken",
        ) from exc


@app.post(
    "/auth/login",
    response_model=TokenResponse,
    dependencies=[Depends(require_csrf_header), Depends(require_login_rate_limit)],
)
def login(
    user_data: UserLogin,
    response: Response,
    session: Annotated[Session, Depends(get_session)],
) -> TokenResponse:
    user = authenticate_user(
        session=session,
        username=user_data.username,
        password=user_data.password,
    )

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(user.id)
    refresh_token = issue_refresh_token(session, user.id)

    session.commit()

    set_refresh_cookie(response, refresh_token)

    return TokenResponse(access_token=access_token)


@app.post(
    "/auth/refresh",
    response_model=TokenResponse,
    dependencies=[Depends(require_csrf_header)],
)
def refresh(
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    refresh_token: Annotated[str, Depends(get_refresh_token_from_cookie)],
) -> TokenResponse:
    tokens = rotate_refresh_token(session, refresh_token)

    if tokens is None:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
        )

    access_token, new_refresh_token = tokens

    session.commit()
    set_refresh_cookie(response, new_refresh_token)

    return TokenResponse(access_token=access_token)


@app.post(
    "/auth/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf_header)],
)
def logout(
    session: Annotated[Session, Depends(get_session)],
    refresh_token: Annotated[
        str | None, Depends(get_optional_refresh_token_from_cookie)
    ],
) -> Response:
    if refresh_token is not None:
        revoke_refresh_token(session, refresh_token)
        session.commit()

    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    delete_refresh_cookie(response)
    return response


@app.get("/users/me", response_model=UserRead)
def get_me(user: Annotated[User, Depends(get_current_user)]) -> User:
    return user
