import hashlib
import logging
import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from auth import hash_password, verify_password
from database import (
    Base,
    engine,
    get_db,
    migrate_user_login_activity_columns,
    migrate_user_role_column,
    promote_admin_account,
)
from models import User
from notifications import (
    get_notification_configuration,
    phone_number_from_mobile,
    send_login_email,
    send_registration_email,
)
from rate_limiter import LoginAttemptLimiter
from schemas import (
    AdminUserResponse,
    LoginChannelStatus,
    LoginNotificationStatus,
    LoginRequest,
    LoginResponse,
    MessageResponse,
    RegisterRequest,
    RoleUpdateRequest,
)
from tokens import (
    ACCESS_TOKEN_MINUTES,
    create_access_token,
    require_admin,
    validate_jwt_secret,
)
from workspace import router as workspace_router

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
login_attempt_limiter = LoginAttemptLimiter()


def _in_app_confirmation_status() -> LoginNotificationStatus:
    email_configured = get_notification_configuration()["emailConfigured"]
    email_status = LoginChannelStatus(
        configured=email_configured,
        sent=False,
        status="Queued" if email_configured else "Not Configured",
        message=(
            "Email confirmation queued for background delivery."
            if email_configured
            else "Email skipped; configure SMTP credentials to enable delivery."
        ),
    )

    def sms_status() -> LoginChannelStatus:
        return LoginChannelStatus(
            configured=False,
            sent=False,
            status="In-App Only",
            message="Confirmation is shown in the app; no SMS was sent.",
        )

    return LoginNotificationStatus(email=email_status, sms=sms_status())


Base.metadata.create_all(bind=engine)
migrate_user_role_column(engine)
migrate_user_login_activity_columns(engine)


def migrate_user_phone_numbers(target_engine: Engine = engine) -> None:
    if not inspect(target_engine).has_table("users"):
        return
    columns = {
        column["name"] for column in inspect(target_engine).get_columns("users")
    }
    if "phone_number" not in columns:
        with target_engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE users ADD COLUMN phone_number VARCHAR(16)")
            )

    with target_engine.begin() as connection:
        legacy_users = connection.execute(
            text(
                "SELECT id, mobile FROM users "
                "WHERE phone_number IS NULL OR phone_number = ''"
            )
        ).all()
        for user_id, mobile in legacy_users:
            connection.execute(
                text("UPDATE users SET phone_number = :phone WHERE id = :user_id"),
                {
                    "phone": phone_number_from_mobile(mobile),
                    "user_id": user_id,
                },
            )

    phone_number_index = next(
        index
        for index in User.__table__.indexes
        if index.name == "ix_users_phone_number"
    )
    phone_number_index.create(bind=target_engine, checkfirst=True)


migrate_user_phone_numbers()
if promote_admin_account(engine):
    logger.info("Granted administrator role to the configured admin email.")


def _is_admin_email(email: str) -> bool:
    configured_admin_email = (
        os.getenv("ADMIN_EMAIL", "").strip().strip("\"'").strip().lower()
    )
    return bool(configured_admin_email) and email.strip().lower() == configured_admin_email


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    validate_jwt_secret()
    yield


app = FastAPI(
    title="Login and Registration API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://localhost:8000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(workspace_router)


@app.get("/")
def health_check() -> dict[str, str]:
    return {"message": "Login and Registration API is running."}


@app.post(
    "/register",
    response_model=MessageResponse,
    status_code=status.HTTP_201_CREATED,
)
def register_user(
    payload: RegisterRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> MessageResponse:
    try:
        phone_number = phone_number_from_mobile(payload.mobile)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="SMS_DEFAULT_COUNTRY_CODE is invalid.",
        ) from exc

    existing_user = db.scalar(
        select(User).where(
            (User.email == payload.email) | (User.mobile == payload.mobile)
        )
    )
    if existing_user:
        if existing_user.email == payload.email:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this mobile number already exists.",
        )

    registered_at = datetime.now(timezone.utc)
    new_user = User(
        email=payload.email,
        mobile=payload.mobile,
        phone_number=phone_number,
        password_hash=hash_password(payload.password),
        role="admin" if _is_admin_email(payload.email) else "user",
    )
    db.add(new_user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        logger.info("Registration rejected because a unique user value already exists.")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email or mobile number already exists.",
        ) from exc

    background_tasks.add_task(send_registration_email, new_user.email, registered_at)
    return MessageResponse(
        message="Registration successful.",
        registered_at=registered_at,
        notifications=_in_app_confirmation_status(),
    )


@app.post("/login", response_model=LoginResponse)
def login_user(
    payload: LoginRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
) -> LoginResponse:
    client_host = request.client.host if request.client else "unknown"
    attempt_key = hashlib.sha256(
        f"{client_host}:{payload.identifier}".encode("utf-8")
    ).hexdigest()
    login_attempt_limiter.check(attempt_key)

    user = db.scalar(
        select(User).where(
            (User.email == payload.identifier) | (User.mobile == payload.identifier)
        )
    )
    if user is None or not verify_password(payload.password, user.password_hash):
        login_attempt_limiter.record_failure(attempt_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid credentials",
        )

    if _is_admin_email(user.email) and user.role != "admin":
        user.role = "admin"
    logged_in_at = datetime.now(timezone.utc)
    user.last_login_at = logged_in_at
    user.login_count = (user.login_count or 0) + 1
    db.commit()
    db.refresh(user)

    background_tasks.add_task(send_login_email, user.email, logged_in_at)
    access_token = create_access_token(user.id, user.role)
    login_attempt_limiter.clear(attempt_key)

    return LoginResponse(
        message="Login successful.",
        id=user.id,
        email=user.email,
        mobile=user.mobile,
        phone_number=user.phone_number,
        role=user.role,
        created_at=user.created_at,
        logged_in_at=logged_in_at,
        notifications=_in_app_confirmation_status(),
        access_token=access_token,
        expires_in=ACCESS_TOKEN_MINUTES * 60,
    )


@app.get("/admin/users", response_model=list[AdminUserResponse])
def list_registered_users(
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
    logged_in_only: bool = False,
) -> list[User]:
    query = select(User)
    if logged_in_only:
        query = query.where(User.last_login_at.is_not(None))
    return list(
        db.scalars(
            query.order_by(User.last_login_at.desc().nullslast(), User.id)
        ).all()
    )


@app.post(
    "/admin/users/{user_id}/role",
    response_model=AdminUserResponse,
)
def update_user_role(
    user_id: int,
    payload: RoleUpdateRequest,
    _admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    user.role = payload.role
    db.commit()
    db.refresh(user)
    return user
