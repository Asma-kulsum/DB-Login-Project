import os
from collections.abc import Generator
from pathlib import Path

from sqlalchemy import DateTime, Integer, create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from dotenv import load_dotenv


load_dotenv(Path(__file__).resolve().parent.parent / ".env")

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./users.db")
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip().strip("\"'").strip().lower()

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def migrate_user_role_column(target_engine: Engine = engine) -> None:
    if not inspect(target_engine).has_table("users"):
        return

    columns = {
        column["name"] for column in inspect(target_engine).get_columns("users")
    }
    if "role" not in columns:
        with target_engine.begin() as connection:
            connection.execute(
                text("ALTER TABLE users ADD COLUMN role VARCHAR(16) NOT NULL DEFAULT 'user'")
            )


def migrate_user_login_activity_columns(target_engine: Engine = engine) -> None:
    if not inspect(target_engine).has_table("users"):
        return

    columns = {
        column["name"] for column in inspect(target_engine).get_columns("users")
    }
    datetime_type = target_engine.dialect.type_compiler.process(
        DateTime(timezone=True)
    )
    integer_type = target_engine.dialect.type_compiler.process(Integer())
    with target_engine.begin() as connection:
        if "last_login_at" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE users ADD COLUMN "
                    f"last_login_at {datetime_type}"
                )
            )
        if "login_count" not in columns:
            connection.execute(
                text(
                    "ALTER TABLE users ADD COLUMN "
                    f"login_count {integer_type} NOT NULL DEFAULT 0"
                )
            )


def promote_admin_account(target_engine: Engine = engine) -> int:
    if not ADMIN_EMAIL:
        return 0
    if not inspect(target_engine).has_table("users"):
        return 0

    columns = {
        column["name"] for column in inspect(target_engine).get_columns("users")
    }
    if "role" not in columns:
        raise RuntimeError("The users.role column must be migrated before admin promotion.")

    with target_engine.begin() as connection:
        result = connection.execute(
            text(
                "UPDATE users SET role = 'admin' "
                "WHERE lower(email) = :admin_email AND role != 'admin'"
            ),
            {"admin_email": ADMIN_EMAIL},
        )
    return result.rowcount
