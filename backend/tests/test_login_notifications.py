import asyncio
import json
import os
import smtplib
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch
from uuid import uuid4

import jwt
from fastapi import BackgroundTasks, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from botocore.exceptions import ClientError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DATABASE_URL"] = "sqlite://"

import main
import notifications
from auth import hash_password
from database import Base, get_db, migrate_user_login_activity_columns
from models import User
from schemas import AdminUserResponse, LoginRequest, RegisterRequest, RoleUpdateRequest
from tokens import create_access_token, get_current_user, require_admin


def make_request(client_host: str = "203.0.113.10") -> Request:
    return Request(
        {
            "type": "http",
            "http_version": "1.1",
            "method": "POST",
            "scheme": "http",
            "path": "/login",
            "raw_path": b"/login",
            "query_string": b"",
            "headers": [],
            "client": (client_host, 12345),
            "server": ("testserver", 80),
        }
    )


class LoginRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(bind=self.engine)()
        self.user = User(
            email="login.test@example.com",
            mobile="9876543210",
            password_hash=hash_password("correct-password"),
        )
        self.session.add(self.user)
        self.session.commit()
        self.notification_settings = patch.dict(
            os.environ,
            {
                "JWT_SECRET_KEY": "test-secret-key-with-at-least-thirty-two-characters",
                "SMTP_HOST": "smtp.example.test",
                "SMTP_USER": "alerts@example.test",
                "SMTP_PASSWORD": "test-smtp-password",
                "AWS_REGION": "ap-south-1",
                "SMS_DEFAULT_COUNTRY_CODE": "+91",
                "ADMIN_EMAIL": "owner@example.test",
            },
        )
        self.notification_settings.start()
        main.login_attempt_limiter.clear_all()

    def tearDown(self) -> None:
        self.notification_settings.stop()
        self.session.close()
        Base.metadata.drop_all(self.engine)
        self.engine.dispose()
        main.login_attempt_limiter.clear_all()

    def login(self, identifier: str, password: str = "correct-password"):
        return main.login_user(
            LoginRequest(identifier=identifier, password=password),
            make_request(),
            BackgroundTasks(),
            self.session,
        )

    def test_successful_login_queues_email_and_shows_in_app_confirmation(self) -> None:
        background_tasks = BackgroundTasks()
        with patch("main.send_login_email") as send_email, patch(
            "notifications.send_login_sms"
        ) as send_sms:
            response = main.login_user(
                LoginRequest(
                    identifier="login.test@example.com",
                    password="correct-password",
                ),
                make_request(),
                background_tasks,
                self.session,
            )
            asyncio.run(background_tasks())

        self.assertEqual(response.message, "Login successful.")
        self.assertTrue(response.access_token)
        self.assertEqual(response.token_type, "bearer")
        self.assertEqual(response.role, "user")
        self.assertEqual(response.notifications.email.status, "Queued")
        self.assertEqual(response.notifications.sms.status, "In-App Only")
        self.assertFalse(response.notifications.email.sent)
        self.assertFalse(response.notifications.sms.sent)
        send_email.assert_called_once_with(
            "login.test@example.com", response.logged_in_at
        )
        send_sms.assert_not_called()

    def test_successful_login_records_last_login_and_increments_count(self) -> None:
        before_login = datetime.now(timezone.utc)

        self.login("login.test@example.com")
        self.login("login.test@example.com")

        self.session.refresh(self.user)
        self.assertEqual(self.user.login_count, 2)
        self.assertIsNotNone(self.user.last_login_at)
        saved_time = self.user.last_login_at.replace(tzinfo=timezone.utc)
        self.assertGreaterEqual(saved_time, before_login)
        self.assertLessEqual(saved_time, datetime.now(timezone.utc))

    def test_registration_stores_country_prefixed_phone_number(self) -> None:
        background_tasks = BackgroundTasks()
        with patch("main.send_registration_email") as send_email:
            result = main.register_user(
                RegisterRequest(
                    email="new.user@example.com",
                    mobile="9876543211",
                    password="correct-password",
                ),
                background_tasks,
                self.session,
            )
            asyncio.run(background_tasks())

        user = self.session.query(User).filter_by(email="new.user@example.com").one()
        self.assertEqual(result.message, "Registration successful.")
        self.assertEqual(user.mobile, "9876543211")
        self.assertEqual(user.phone_number, "+919876543211")
        self.assertEqual(user.role, "user")
        self.assertEqual(result.notifications.email.status, "Queued")
        self.assertEqual(result.notifications.sms.status, "In-App Only")
        send_email.assert_called_once_with("new.user@example.com", result.registered_at)

    def test_registration_succeeds_without_external_notifications(self) -> None:
        background_tasks = BackgroundTasks()
        with patch(
            "notifications.smtplib.SMTP",
            side_effect=smtplib.SMTPException("simulated provider outage"),
        ), self.assertLogs("notifications", level="WARNING"):
            result = main.register_user(
                RegisterRequest(
                    email="delivery.failure@example.com",
                    mobile="9876543220",
                    password="correct-password",
                ),
                background_tasks,
                self.session,
            )
            asyncio.run(background_tasks())

        self.assertEqual(result.message, "Registration successful.")
        self.assertEqual(result.notifications.email.status, "Queued")
        self.assertEqual(result.notifications.sms.status, "In-App Only")
        self.assertIsNotNone(
            self.session.query(User)
            .filter_by(email="delivery.failure@example.com")
            .one()
        )

    def test_admin_email_is_granted_admin_role_on_registration(self) -> None:
        with patch.dict(os.environ, {"ADMIN_EMAIL": "OWNER@example.com"}):
            main.register_user(
                RegisterRequest(
                    email="owner@example.com",
                    mobile="9876543213",
                    password="correct-password",
                ),
                BackgroundTasks(),
                self.session,
            )

        user = self.session.query(User).filter_by(email="owner@example.com").one()
        self.assertEqual(user.role, "admin")

    def test_registration_does_not_promote_anyone_without_admin_email(self) -> None:
        with patch.dict(os.environ, {"ADMIN_EMAIL": ""}):
            main.register_user(
                RegisterRequest(
                    email="owner@example.com",
                    mobile="9876543213",
                    password="correct-password",
                ),
                BackgroundTasks(),
                self.session,
            )

        user = self.session.query(User).filter_by(email="owner@example.com").one()
        self.assertEqual(user.role, "user")

    def test_admin_email_login_promotes_existing_account_and_embeds_role(self) -> None:
        with patch.dict(os.environ, {"ADMIN_EMAIL": "login.test@example.com"}):
            response = self.login("login.test@example.com")

        self.assertEqual(response.role, "admin")
        self.assertEqual(jwt.decode(
            response.access_token,
            os.environ["JWT_SECRET_KEY"],
            algorithms=["HS256"],
        )["role"], "admin")

    def test_client_role_does_not_grant_admin_access(self) -> None:
        payload = LoginRequest.model_validate(
            {
                "identifier": "login.test@example.com",
                "password": "correct-password",
                "role": "Admin",
            }
        )
        response = main.login_user(
            payload, make_request(), BackgroundTasks(), self.session
        )

        self.assertEqual(response.role, "user")

    def test_login_confirmation_is_not_dependent_on_provider_configuration(self) -> None:
        with patch.dict(
            os.environ,
            {"JWT_SECRET_KEY": "test-secret-key-with-at-least-thirty-two-characters"},
            clear=True,
        ):
            response = self.login("login.test@example.com")

        self.assertEqual(response.message, "Login successful.")
        self.assertEqual(response.notifications.email.status, "Not Configured")
        self.assertEqual(response.notifications.sms.status, "In-App Only")

    def test_admin_routes_list_safe_user_data_and_change_roles(self) -> None:
        self.user.role = "admin"
        target = User(
            email="target@example.com",
            mobile="9876543214",
            password_hash=hash_password("correct-password"),
        )
        self.session.add(target)
        self.session.commit()

        users = main.list_registered_users(self.user, self.session, False)
        serialized = [AdminUserResponse.model_validate(user).model_dump() for user in users]
        self.assertNotIn("password_hash", serialized[0])
        self.assertIn("last_login_at", serialized[0])
        self.assertIn("login_count", serialized[0])

        updated = main.update_user_role(
            target.id,
            RoleUpdateRequest(role="admin"),
            self.user,
            self.session,
        )
        self.assertEqual(updated.role, "admin")
        self.assertEqual(self.session.get(User, target.id).role, "admin")

    def test_admin_user_listing_filters_to_logged_in_users(self) -> None:
        self.user.role = "admin"
        self.user.last_login_at = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
        self.user.login_count = 2
        never_logged_in = User(
            email="new.user@example.com",
            mobile="9876543214",
            password_hash=hash_password("correct-password"),
        )
        earlier_login = User(
            email="earlier.user@example.com",
            mobile="9876543215",
            password_hash=hash_password("correct-password"),
            last_login_at=datetime(2026, 12, 13, 12, tzinfo=timezone.utc),
            login_count=1,
        )
        self.session.add_all([never_logged_in, earlier_login])
        self.session.commit()

        all_users = main.list_registered_users(self.user, self.session)
        logged_in_users = main.list_registered_users(
            self.user, self.session, logged_in_only=True
        )

        self.assertEqual(len(all_users), 3)
        self.assertEqual(
            [user.email for user in all_users],
            [
                "login.test@example.com",
                "earlier.user@example.com",
                "new.user@example.com",
            ],
        )
        self.assertEqual(
            [user.email for user in logged_in_users],
            ["login.test@example.com", "earlier.user@example.com"],
        )
        self.assertNotIn(never_logged_in, logged_in_users)

    def test_admin_users_http_filter_and_non_admin_authorization(self) -> None:
        self.user.role = "admin"
        self.user.last_login_at = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
        self.user.login_count = 3
        never_logged_in = User(
            email="not.logged.in@example.com",
            mobile="9876543214",
            password_hash=hash_password("correct-password"),
        )
        self.session.add(never_logged_in)
        self.session.commit()

        original_overrides = main.app.dependency_overrides.copy()
        main.app.dependency_overrides[get_db] = lambda: self.session
        try:
            admin_token = create_access_token(self.user.id, self.user.role)
            admin_status, admin_body = self._get_admin_users_response(admin_token)
            user_token = create_access_token(never_logged_in.id, never_logged_in.role)
            user_status, _ = self._get_admin_users_response(user_token)
        finally:
            main.app.dependency_overrides = original_overrides

        self.assertEqual(admin_status, 200)
        admin_users = json.loads(admin_body)
        self.assertEqual([entry["id"] for entry in admin_users], [self.user.id])
        self.assertEqual(admin_users[0]["login_count"], 3)
        self.assertEqual(user_status, 403)

    def test_demoted_admin_cannot_reuse_unexpired_token_for_admin_route(self) -> None:
        self.user.role = "admin"
        self.session.commit()
        token = create_access_token(self.user.id, self.user.role)

        main.update_user_role(
            self.user.id,
            RoleUpdateRequest(role="user"),
            self.user,
            self.session,
        )
        original_overrides = main.app.dependency_overrides.copy()
        main.app.dependency_overrides[get_db] = lambda: self.session
        try:
            status_code, _ = self._get_admin_users_response(token)
        finally:
            main.app.dependency_overrides = original_overrides

        self.assertEqual(status_code, 401)

    @staticmethod
    def _get_admin_users_response(token: str) -> tuple[int, bytes]:
        async def make_request() -> tuple[int, bytes]:
            messages = []
            received_body = False

            async def receive():
                nonlocal received_body
                if received_body:
                    return {"type": "http.disconnect"}
                received_body = True
                return {
                    "type": "http.request",
                    "body": b"",
                    "more_body": False,
                }

            async def send(message):
                messages.append(message)

            path = "/admin/users"
            await main.app(
                {
                    "type": "http",
                    "asgi": {"version": "3.0", "spec_version": "2.3"},
                    "http_version": "1.1",
                    "method": "GET",
                    "scheme": "http",
                    "path": path,
                    "raw_path": path.encode("ascii"),
                    "query_string": b"logged_in_only=true",
                    "headers": [
                        (b"authorization", f"Bearer {token}".encode("ascii"))
                    ],
                    "client": ("testclient", 12345),
                    "server": ("testserver", 80),
                    "root_path": "",
                },
                receive,
                send,
            )
            status_code = next(
                message["status"]
                for message in messages
                if message["type"] == "http.response.start"
            )
            response_body = b"".join(
                message.get("body", b"")
                for message in messages
                if message["type"] == "http.response.body"
            )
            return status_code, response_body

        return asyncio.run(make_request())

    def test_non_admin_cannot_access_admin_user_listing(self) -> None:
        token = create_access_token(self.user.id, self.user.role)
        credentials = HTTPAuthorizationCredentials(
            scheme="Bearer", credentials=token
        )
        current_user = get_current_user(credentials, self.session)

        with self.assertRaises(HTTPException) as forbidden:
            require_admin(current_user, self.session)

        self.assertEqual(forbidden.exception.status_code, 403)

    def test_role_migration_adds_user_default_to_existing_table(self) -> None:
        legacy_engine = create_engine("sqlite://")
        try:
            with legacy_engine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)"
                    )
                )
                connection.execute(
                    text("INSERT INTO users (id, email) VALUES (1, 'legacy@example.test')")
                )

            main.migrate_user_role_column(legacy_engine)

            with legacy_engine.connect() as connection:
                role = connection.execute(
                    text("SELECT role FROM users WHERE id = 1")
                ).scalar_one()
            self.assertEqual(role, "user")
        finally:
            legacy_engine.dispose()

    def test_login_activity_columns_are_added_to_existing_users_table(self) -> None:
        legacy_engine = create_engine("sqlite://")
        try:
            with legacy_engine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)"
                    )
                )
                connection.execute(
                    text("INSERT INTO users (id, email) VALUES (1, 'legacy@example.test')")
                )

            migrate_user_login_activity_columns(legacy_engine)

            with legacy_engine.connect() as connection:
                columns = {
                    row[1] for row in connection.execute(text("PRAGMA table_info(users)"))
                }
                login_count, last_login_at = connection.execute(
                    text(
                        "SELECT login_count, last_login_at FROM users WHERE id = 1"
                    )
                ).one()
            self.assertIn("last_login_at", columns)
            self.assertIn("login_count", columns)
            self.assertEqual(login_count, 0)
            self.assertIsNone(last_login_at)
        finally:
            legacy_engine.dispose()

    def test_startup_promotion_sets_the_configured_admin_without_losing_users(self) -> None:
        promotion_engine = create_engine("sqlite://")
        try:
            with promotion_engine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, "
                        "role VARCHAR(16) NOT NULL DEFAULT 'user')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO users (id, email) VALUES "
                        "(1, 'admin@example.com'), (2, 'regular@example.com')"
                    )
                )

            with patch("database.ADMIN_EMAIL", "admin@example.com"):
                affected_rows = main.promote_admin_account(promotion_engine)

            with promotion_engine.connect() as connection:
                roles = connection.execute(
                    text("SELECT email, role FROM users ORDER BY id")
                ).all()
            self.assertEqual(affected_rows, 1)
            self.assertEqual(roles[0].role, "admin")
            self.assertEqual(roles[1].role, "user")
        finally:
            promotion_engine.dispose()

    def test_startup_promotion_is_disabled_without_admin_email(self) -> None:
        promotion_engine = create_engine("sqlite://")
        try:
            with promotion_engine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT, "
                        "role VARCHAR(16) NOT NULL DEFAULT 'user')"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO users (id, email) VALUES "
                        "(1, 'admin@example.com')"
                    )
                )

            with patch("database.ADMIN_EMAIL", ""):
                affected_rows = main.promote_admin_account(promotion_engine)

            with promotion_engine.connect() as connection:
                role = connection.execute(
                    text("SELECT role FROM users WHERE id = 1")
                ).scalar_one()
            self.assertEqual(affected_rows, 0)
            self.assertEqual(role, "user")
        finally:
            promotion_engine.dispose()

    def test_existing_users_table_is_migrated_and_backfilled(self) -> None:
        legacy_engine = create_engine("sqlite://")
        try:
            with legacy_engine.begin() as connection:
                connection.execute(
                    text(
                        "CREATE TABLE users ("
                        "id INTEGER PRIMARY KEY, "
                        "email VARCHAR(254) NOT NULL, "
                        "mobile VARCHAR(10) NOT NULL, "
                        "password_hash VARCHAR(255) NOT NULL)"
                    )
                )
                connection.execute(
                    text(
                        "INSERT INTO users (id, email, mobile, password_hash) "
                        "VALUES (1, 'legacy@example.test', '9876543212', 'hash')"
                    )
                )

            main.migrate_user_phone_numbers(legacy_engine)

            with legacy_engine.connect() as connection:
                phone_number = connection.execute(
                    text("SELECT phone_number FROM users WHERE id = 1")
                ).scalar_one()
            self.assertEqual(phone_number, "+919876543212")
        finally:
            legacy_engine.dispose()

    def test_successful_login_by_mobile_uses_in_app_confirmation(self) -> None:
        with patch("main.send_login_email") as send_email, patch(
            "notifications.send_login_sms"
        ) as send_sms:
            response = self.login("9876543210")

        self.assertEqual(response.mobile, "9876543210")
        self.assertEqual(response.notifications.email.status, "Queued")
        self.assertEqual(response.notifications.sms.status, "In-App Only")
        send_email.assert_not_called()
        send_sms.assert_not_called()

    def test_failed_login_sends_no_alerts(self) -> None:
        with patch("main.send_login_email") as send_email, patch(
            "notifications.send_login_sms"
        ) as send_sms:
            with self.assertRaises(HTTPException) as error:
                self.login("login.test@example.com", "incorrect-password")

        self.assertEqual(error.exception.status_code, 401)
        self.assertEqual(error.exception.detail, "Invalid credentials")
        send_email.assert_not_called()
        send_sms.assert_not_called()

    def test_unknown_user_and_wrong_password_have_identical_login_errors(self) -> None:
        errors = []
        for identifier, password in (
            ("missing.user@example.com", "correct-password"),
            ("login.test@example.com", "incorrect-password"),
        ):
            with self.subTest(identifier=identifier):
                with self.assertRaises(HTTPException) as error:
                    self.login(identifier, password)
                errors.append(
                    (error.exception.status_code, error.exception.detail)
                )

        self.assertEqual(errors, [(401, "Invalid credentials")] * 2)

    def test_sixth_failed_attempt_is_rate_limited(self) -> None:
        for _ in range(5):
            with self.assertRaises(HTTPException) as error:
                self.login("login.test@example.com", "incorrect-password")
            self.assertEqual(error.exception.status_code, 401)

        with self.assertRaises(HTTPException) as limited_error:
            self.login("login.test@example.com", "incorrect-password")

        self.assertEqual(limited_error.exception.status_code, 429)
        self.assertIn("Retry-After", limited_error.exception.headers)

    def test_smtp_failures_do_not_change_registration_or_login_http_status(self) -> None:
        original_overrides = main.app.dependency_overrides.copy()
        main.app.dependency_overrides[get_db] = lambda: self.session
        try:
            with patch(
                "notifications.smtplib.SMTP",
                side_effect=smtplib.SMTPException("simulated provider outage"),
            ), self.assertLogs("notifications", level="WARNING"):
                register_status, _ = self._post_auth_response(
                    "/register",
                    {
                        "email": "smtp.failure@example.com",
                        "mobile": "9876543230",
                        "password": "correct-password",
                    },
                )
                login_status, _ = self._post_auth_response(
                    "/login",
                    {
                        "identifier": "login.test@example.com",
                        "password": "correct-password",
                    },
                )
        finally:
            main.app.dependency_overrides = original_overrides

        self.assertEqual(register_status, 201)
        self.assertEqual(login_status, 200)

    @staticmethod
    def _post_auth_response(path: str, payload: dict) -> tuple[int, bytes]:
        async def make_request() -> tuple[int, bytes]:
            messages = []
            received_body = False
            body = json.dumps(payload).encode("utf-8")

            async def receive():
                nonlocal received_body
                if received_body:
                    return {"type": "http.disconnect"}
                received_body = True
                return {
                    "type": "http.request",
                    "body": body,
                    "more_body": False,
                }

            async def send(message):
                messages.append(message)

            await main.app(
                {
                    "type": "http",
                    "asgi": {"version": "3.0", "spec_version": "2.3"},
                    "http_version": "1.1",
                    "method": "POST",
                    "scheme": "http",
                    "path": path,
                    "raw_path": path.encode("ascii"),
                    "query_string": b"",
                    "headers": [(b"content-type", b"application/json")],
                    "client": ("testclient", 12345),
                    "server": ("testserver", 80),
                    "root_path": "",
                },
                receive,
                send,
            )
            status_code = next(
                message["status"]
                for message in messages
                if message["type"] == "http.response.start"
            )
            response_body = b"".join(
                message.get("body", b"")
                for message in messages
                if message["type"] == "http.response.body"
            )
            return status_code, response_body

        return asyncio.run(make_request())


class NotificationProviderTests(unittest.TestCase):
    def setUp(self) -> None:
        self.login_time = datetime(2026, 12, 2, 12, 0, tzinfo=timezone.utc)

    def test_smtp_failure_is_reported_without_claiming_success(self) -> None:
        settings = {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "587",
            "SMTP_USER": "alerts@example.test",
            "SMTP_PASSWORD": "test-smtp-password",
            "SMTP_FROM_EMAIL": "alerts@example.test",
        }
        with patch.dict(os.environ, settings, clear=True), patch(
            "notifications.smtplib.SMTP",
            side_effect=smtplib.SMTPException("simulated provider outage"),
        ), self.assertLogs("notifications", level="WARNING") as captured:
            result = notifications.send_login_email(
                f"smtp-{uuid4().hex}@example.test", self.login_time
            )

        self.assertFalse(result)
        self.assertIn("simulated provider outage", captured.output[0])

    def test_smtp_uses_gmail_starttls_on_port_587(self) -> None:
        settings = {
            "SMTP_USER": "alerts@gmail.com",
            "SMTP_PASSWORD": "real-app-password",
            "SMTP_FROM_EMAIL": "alerts@gmail.com",
            "SMTP_PORT": "587",
        }
        smtp = MagicMock()
        smtp.__enter__.return_value = smtp
        smtp.send_message.return_value = {}
        with patch.dict(os.environ, settings, clear=True), patch(
            "notifications.smtplib.SMTP", return_value=smtp
        ) as smtp_factory:
            result = notifications.send_login_email("account@example.test", self.login_time)

        self.assertTrue(result)
        smtp_factory.assert_called_once_with("smtp.gmail.com", 587, timeout=10)
        smtp.starttls.assert_called_once()
        smtp.login.assert_called_once_with("alerts@gmail.com", "real-app-password")

    def test_email_contains_exact_login_details(self) -> None:
        settings = {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "587",
            "SMTP_USER": "alerts@example.test",
            "SMTP_PASSWORD": "test-smtp-password",
            "SMTP_FROM_EMAIL": "alerts@example.test",
        }
        smtp = MagicMock()
        smtp.__enter__.return_value = smtp
        smtp.send_message.return_value = {}
        with patch.dict(os.environ, settings, clear=True), patch(
            "notifications.smtplib.SMTP", return_value=smtp
        ):
            result = notifications.send_login_email(
                "account@example.test", self.login_time
            )

        message = smtp.send_message.call_args.args[0]
        content = message.get_body(preferencelist=("plain",)).get_content()
        self.assertTrue(result)
        self.assertEqual(
            message["Subject"], "Login Confirmation - Database Management System"
        )
        self.assertIn(
            "Your account login was recorded on 02 Dec 2026, 05:30 PM IST.",
            content,
        )
        self.assertNotIn("correct-password", content)

    def test_sns_failure_is_reported_without_claiming_success(self) -> None:
        settings = {
            "AWS_REGION": "ap-south-1",
            "SMS_DEFAULT_COUNTRY_CODE": "+91",
        }
        sns_client = MagicMock()
        sns_client.publish.side_effect = ClientError(
            {"Error": {"Code": "AccessDeniedException", "Message": "simulated provider outage"}},
            "Publish",
        )
        with patch.dict(os.environ, settings, clear=True), patch(
            "notifications.boto3.client", return_value=sns_client
        ), self.assertLogs("notifications", level="WARNING") as captured:
            result = notifications.send_login_sms("9876543211", self.login_time)

        self.assertTrue(result["configured"])
        self.assertFalse(result["sent"])
        self.assertIn("simulated provider outage", result["message"])
        self.assertEqual(result["status"], "Failed")
        self.assertIn("simulated provider outage", captured.output[0])

    def test_registration_email_and_sms_include_ist_timestamp(self) -> None:
        settings = {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_USER": "alerts@example.test",
            "SMTP_PASSWORD": "test-smtp-password",
            "SMTP_FROM_EMAIL": "alerts@example.test",
            "AWS_REGION": "ap-south-1",
            "SMS_DEFAULT_COUNTRY_CODE": "+91",
        }
        smtp = MagicMock()
        smtp.__enter__.return_value = smtp
        smtp.send_message.return_value = {}
        sns_client = MagicMock()
        sns_client.publish.return_value = {"MessageId": "test-message-id"}
        with patch.dict(os.environ, settings, clear=True), patch(
            "notifications.smtplib.SMTP", return_value=smtp
        ), patch("notifications.boto3.client", return_value=sns_client):
            result = notifications.send_registration_notifications(
                "new.user@example.test", "+919876543210", "Admin"
            )

        email_body = smtp.send_message.call_args.args[0]
        plain_email = email_body.get_body(preferencelist=("plain",)).get_content()
        sms_body = sns_client.publish.call_args.kwargs["Message"]
        self.assertEqual(email_body["To"], "new.user@example.test")
        self.assertEqual(
            sns_client.publish.call_args.kwargs["PhoneNumber"], "+919876543210"
        )
        self.assertEqual(result["email"]["status"], "Sent")
        self.assertEqual(result["sms"]["status"], "Sent")
        self.assertIn("Registration confirmation", plain_email)
        self.assertIn("was recorded on", plain_email)
        self.assertIn("IST", plain_email)
        self.assertIn("was created as Admin on", sms_body)
        self.assertIn("new.user@example.test", sms_body)
        self.assertIn("IST", sms_body)

    def test_sms_uses_country_code_and_confirms_successful_login(self) -> None:
        settings = {
            "AWS_REGION": "ap-south-1",
            "SMS_DEFAULT_COUNTRY_CODE": "+91",
        }
        sns_client = MagicMock()
        sns_client.publish.return_value = {"MessageId": "test-message-id"}
        with patch.dict(os.environ, settings, clear=True), patch(
            "notifications.boto3.client", return_value=sns_client
        ):
            result = notifications.send_login_sms(
                "9876543210", self.login_time, "User", "account@example.test"
            )

        self.assertTrue(result["sent"])
        kwargs = sns_client.publish.call_args.kwargs
        self.assertEqual(kwargs["PhoneNumber"], "+919876543210")
        self.assertEqual(
            kwargs["Message"],
            "Login successful: Your Database Management System account "
            "(account@example.test) was accessed as User on "
            "02 Dec 2026, 05:30 PM IST. If this wasn't you, secure your account.",
        )

    def test_environment_values_trim_whitespace_and_quotes(self) -> None:
        with patch.dict(
            os.environ,
            {"SMTP_USER": '  " alerts@gmail.com "  '},
            clear=True,
        ):
            self.assertEqual(
                notifications._environment_value("SMTP_USER"),
                "alerts@gmail.com",
            )

    def test_sms_uses_stored_international_phone_number(self) -> None:
        settings = {
            "AWS_REGION": "ap-south-1",
            "SMS_DEFAULT_COUNTRY_CODE": "+91",
        }
        sns_client = MagicMock()
        sns_client.publish.return_value = {"MessageId": "test-message-id"}
        with patch.dict(os.environ, settings, clear=True), patch(
            "notifications.boto3.client", return_value=sns_client
        ):
            result = notifications.send_login_sms(
                "+919876543210", self.login_time, "Admin", "account@example.test"
            )

        self.assertTrue(result["sent"])
        self.assertEqual(
            sns_client.publish.call_args.kwargs["PhoneNumber"], "+919876543210"
        )
        self.assertEqual(
            sns_client.publish.call_args.kwargs["Message"],
            "Login successful: Your Database Management System account "
            "(account@example.test) was accessed as Admin on "
            "02 Dec 2026, 05:30 PM IST. If this wasn't you, secure your account.",
        )

    def test_email_is_sent_on_every_successful_login(self) -> None:
        settings = {
            "SMTP_HOST": "smtp.example.test",
            "SMTP_PORT": "587",
            "SMTP_USER": "alerts@example.test",
            "SMTP_PASSWORD": "test-smtp-password",
            "SMTP_FROM_EMAIL": "alerts@example.test",
        }
        smtp = MagicMock()
        smtp.__enter__.return_value = smtp
        smtp.send_message.return_value = {}
        recipient = f"repeat-{uuid4().hex}@example.test"
        with patch.dict(os.environ, settings, clear=True), patch(
            "notifications.smtplib.SMTP", return_value=smtp
        ) as smtp_factory:
            first = notifications.send_login_email(recipient, self.login_time)
            second = notifications.send_login_email(recipient, self.login_time)

        self.assertTrue(first)
        self.assertTrue(second)
        self.assertEqual(smtp_factory.call_count, 2)
        self.assertEqual(smtp.send_message.call_count, 2)

    def test_provider_configuration_uses_requested_environment_names(self) -> None:
        settings = {
            "SMTP_USER": "db-alerts@example.test",
            "SMTP_PASSWORD": "real-smtp-password",
            "AWS_REGION": "us-east-1",
        }
        with patch.dict(os.environ, settings, clear=True):
            configuration = notifications.get_notification_configuration()

        self.assertEqual(
            configuration,
            {"emailConfigured": True, "smsConfigured": True},
        )

    def test_example_dot_com_credentials_are_unconfigured(self) -> None:
        settings = {
            "SMTP_HOST": "smtp.gmail.com",
            "SMTP_USER": "alerts@example.com",
            "SMTP_PASSWORD": "not-a-placeholder-password",
            "SMTP_FROM_EMAIL": "alerts@example.com",
        }
        with patch.dict(os.environ, settings, clear=True):
            configuration = notifications.get_notification_configuration()

        self.assertFalse(configuration["emailConfigured"])

    def test_example_credentials_are_not_reported_as_configured(self) -> None:
        settings = {
            "SMTP_USER": "your_email@gmail.com",
            "SMTP_PASSWORD": "your_16_char_gmail_app_password",
            "AWS_REGION": "replace-with-aws-region",
        }
        with patch.dict(os.environ, settings, clear=True):
            configuration = notifications.get_notification_configuration()

        self.assertEqual(
            configuration,
            {"emailConfigured": False, "smsConfigured": False},
        )

    def test_replace_with_credentials_are_not_reported_as_configured(self) -> None:
        settings = {
            "SMTP_USER": "admin@example.com",
            "SMTP_PASSWORD": "REPLACE_WITH_NEW_16_CHAR_GMAIL_APP_PASSWORD",
            "SMTP_FROM_EMAIL": "admin@example.com",
            "AWS_REGION": "REPLACE_WITH_AWS_REGION",
        }
        with patch.dict(os.environ, settings, clear=True):
            configuration = notifications.get_notification_configuration()

        self.assertEqual(
            configuration,
            {"emailConfigured": False, "smsConfigured": False},
        )


if __name__ == "__main__":
    unittest.main()
