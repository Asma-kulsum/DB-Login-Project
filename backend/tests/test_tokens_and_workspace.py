import asyncio
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import jwt
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DATABASE_URL"] = "sqlite://"

import workspace
import main
from auth import hash_password
from database import Base
from models import User
from tokens import (
    create_access_token,
    get_current_user,
    require_admin,
    validate_jwt_secret,
)


class JwtStartupTests(unittest.TestCase):
    def test_application_startup_rejects_missing_or_short_jwt_secrets(self) -> None:
        async def start_application() -> None:
            async with main.lifespan(main.app):
                return

        for secret in ("", "s" * 31):
            with self.subTest(secret_length=len(secret)):
                with patch.dict(os.environ, {"JWT_SECRET_KEY": secret}):
                    with self.assertRaisesRegex(RuntimeError, "at least 32 characters"):
                        asyncio.run(start_application())

    def test_jwt_secret_validation_accepts_a_32_character_secret(self) -> None:
        with patch.dict(os.environ, {"JWT_SECRET_KEY": "s" * 32}):
            validate_jwt_secret()


class TokenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(bind=self.engine)()
        self.user = User(
            email="token.test@example.com",
            mobile="9876543210",
            password_hash=hash_password("correct-password"),
        )
        self.session.add(self.user)
        self.session.commit()
        self.secret = "unit-test-jwt-secret-that-is-long-enough"
        self.secret_override = patch.dict(os.environ, {"JWT_SECRET_KEY": self.secret})
        self.secret_override.start()

    def tearDown(self) -> None:
        self.secret_override.stop()
        self.session.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()

    def test_signed_token_resolves_to_the_account(self) -> None:
        token = create_access_token(self.user.id, self.user.role)
        payload = jwt.decode(token, self.secret, algorithms=["HS256"])
        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=token
        )

        current_user = get_current_user(credentials, self.session)

        self.assertEqual(current_user.id, self.user.id)
        self.assertEqual(payload["role"], self.user.role)

    def test_non_admin_is_forbidden_and_role_changes_invalidate_old_tokens(self) -> None:
        token = create_access_token(self.user.id, self.user.role)
        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=token
        )
        with self.assertRaises(HTTPException) as forbidden:
            require_admin(self.user, self.session)
        self.assertEqual(forbidden.exception.status_code, 403)

        self.user.role = "admin"
        with self.assertRaises(HTTPException) as stale_token:
            get_current_user(credentials, self.session)
        self.assertEqual(stale_token.exception.status_code, 401)

    def test_demoted_admin_loses_access_with_an_unexpired_token(self) -> None:
        self.user.role = "admin"
        self.session.commit()
        token = create_access_token(self.user.id, self.user.role)
        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=token
        )
        authenticated_user = get_current_user(credentials, self.session)
        self.assertEqual(authenticated_user.role, "admin")

        self.user.role = "user"
        self.session.commit()
        with self.assertRaises(HTTPException) as expired_admin:
            get_current_user(credentials, self.session)
        self.assertEqual(expired_admin.exception.status_code, 401)

        stale_admin = User(id=self.user.id, role="admin")

        with self.assertRaises(HTTPException) as forbidden:
            require_admin(stale_admin, self.session)

        self.assertEqual(forbidden.exception.status_code, 403)

    def test_expired_token_is_rejected(self) -> None:
        expired_token = jwt.encode(
            {
                "sub": str(self.user.id),
                "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
            },
            self.secret,
            algorithm="HS256",
        )
        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=expired_token
        )

        with self.assertRaises(HTTPException) as error:
            get_current_user(credentials, self.session)

        self.assertEqual(error.exception.status_code, 401)

    def test_missing_token_is_rejected(self) -> None:
        with self.assertRaises(HTTPException) as error:
            get_current_user(None, self.session)

        self.assertEqual(error.exception.status_code, 401)


class WorkspaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory()
        self.original_workspace_directory = workspace.WORKSPACES_DIR
        workspace.WORKSPACES_DIR = Path(self.temp_directory.name)

    def tearDown(self) -> None:
        workspace.WORKSPACES_DIR = self.original_workspace_directory
        self.temp_directory.cleanup()

    def test_user_can_create_insert_and_select_in_their_workspace(self) -> None:
        workspace.execute_user_sql(
            1,
            "CREATE TABLE notes (id INTEGER PRIMARY KEY, title TEXT NOT NULL)",
        )
        workspace.execute_user_sql(
            1, "INSERT INTO notes (title) VALUES ('A private note')"
        )

        result = workspace.execute_user_sql(1, "SELECT id, title FROM notes")

        self.assertEqual(result.columns, ["id", "title"])
        self.assertEqual(result.rows, [[1, "A private note"]])
        self.assertEqual(workspace.list_user_tables(1), ["notes"])

    def test_another_account_has_a_separate_empty_workspace(self) -> None:
        workspace.execute_user_sql(
            1, "CREATE TABLE private_data (value TEXT)"
        )

        self.assertEqual(workspace.list_user_tables(2), [])

    def test_notification_configuration_is_read_dynamically(self) -> None:
        settings = patch.dict(
            os.environ,
            {
                "SMTP_USER": "alerts@example.test",
                "SMTP_PASSWORD": "smtp-secret",
                "AWS_REGION": "ap-south-1",
            },
            clear=True,
        )
        with settings:
            configured = workspace.get_workspace_notification_status(
                self._test_user()
            )
        self.assertEqual(
            configured,
            {"emailConfigured": True, "smsConfigured": True},
        )

    def test_replace_with_credentials_are_unconfigured_in_workspace_status(self) -> None:
        settings = {
            "SMTP_HOST": "smtp.gmail.com",
            "SMTP_PORT": "587",
            "SMTP_USER": "alerts@example.test",
            "SMTP_PASSWORD": "REPLACE_WITH_NEW_16_CHAR_GMAIL_APP_PASSWORD",
            "SMTP_FROM_EMAIL": "alerts@example.test",
            "SMTP_USE_STARTTLS": "true",
            "AWS_REGION": "REPLACE_WITH_AWS_REGION",
            "SMS_DEFAULT_COUNTRY_CODE": "+91",
        }
        with patch.dict(os.environ, settings, clear=True):
            configured = workspace.get_workspace_notification_status(
                self._test_user()
            )

        self.assertEqual(
            configured,
            {"emailConfigured": False, "smsConfigured": False},
        )

    @staticmethod
    def _test_user() -> User:
        return User(id=1, email="workspace@example.test", mobile="9876543210", password_hash="hash")

    def test_file_access_and_multi_statement_sql_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            workspace.execute_user_sql(1, "ATTACH DATABASE 'other.db' AS other")
        with self.assertRaises(ValueError):
            workspace.execute_user_sql(1, "PRAGMA user_version")
        with self.assertRaises(ValueError):
            workspace.execute_user_sql(1, "SELECT 1; SELECT 2")

    def test_authorizer_blocks_pragma_and_attach_even_after_leading_comments(self) -> None:
        connection = workspace._open_workspace(1)
        try:
            with self.assertRaises(sqlite3.DatabaseError):
                connection.execute("-- leading comment\nPRAGMA user_version")
            with self.assertRaises(sqlite3.DatabaseError):
                connection.execute(
                    "/* leading comment */ ATTACH DATABASE 'other.db' AS other"
                )
            with self.assertRaises(sqlite3.DatabaseError):
                connection.execute("SELECT load_extension('extension')")
            with self.assertRaises(sqlite3.DatabaseError):
                connection.execute("BEGIN")
        finally:
            connection.close()

        with self.assertRaises(ValueError):
            workspace.execute_user_sql(1, "-- leading comment\nPRAGMA user_version")
        with self.assertRaises(ValueError):
            workspace.execute_user_sql(
                1, "/* leading comment */ ATTACH DATABASE 'other.db' AS other"
            )

    def test_authorizer_allows_safe_builtin_functions(self) -> None:
        result = workspace.execute_user_sql(
            1, "SELECT lower('HELLO'), coalesce(NULL, 'value'), length('abc')"
        )

        self.assertEqual(result.rows, [["hello", "value", 3]])

    def test_workspace_rejects_writes_when_database_exceeds_storage_cap(self) -> None:
        database_path = workspace.workspace_database_path(1)
        database_path.parent.mkdir(parents=True, exist_ok=True)
        database_path.write_bytes(b"x" * (workspace._MAX_WORKSPACE_SIZE_BYTES + 1))

        for statement in (
            "INSERT INTO too_large (value) VALUES ('x')",
            "UPDATE too_large SET value = 'x'",
            "DELETE FROM too_large",
            "CREATE TABLE too_large (value TEXT)",
            "ALTER TABLE too_large ADD COLUMN other TEXT",
            "DROP TABLE too_large",
        ):
            with self.subTest(statement=statement):
                with self.assertRaisesRegex(ValueError, "5 MB storage limit"):
                    workspace.execute_user_sql(1, statement)

    def test_comments_are_ignored_when_checking_statement_count(self) -> None:
        result = workspace.execute_user_sql(
            1, "-- leading comment\nSELECT 'value; still one statement' AS item; -- trailing"
        )

        self.assertEqual(result.rows, [["value; still one statement"]])


if __name__ == "__main__":
    unittest.main()
