import logging
import os
import re
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Literal, TypedDict

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

logger = logging.getLogger(__name__)

LoginRole = Literal["Admin", "User"]


class NotificationResult(TypedDict):
    configured: bool
    sent: bool
    status: str
    message: str


def _result(configured: bool, sent: bool, message: str) -> NotificationResult:
    if sent:
        result_status = "Sent"
    elif not configured:
        result_status = "Not Configured"
    else:
        result_status = "Failed"
    return {
        "configured": configured,
        "sent": sent,
        "status": result_status,
        "message": message,
    }


def _environment_value(*names: str) -> str:
    for name in names:
        value = os.getenv(name, "").strip().strip("\"'").strip()
        if value:
            return value
    return ""


def _is_real_setting(value: str) -> bool:
    normalized = value.lower().replace("_", "-")
    domain = normalized.rsplit("@", 1)[-1]
    is_example_domain = domain == "example.com" or domain.endswith(".example.com")
    return (
        bool(value)
        and value != "+1234567890"
        and not is_example_domain
        and not normalized.startswith(
            ("your-", "your@", "replace-with", "change-me")
        )
    )


def phone_number_from_mobile(mobile: str) -> str:
    country_code = _environment_value("SMS_DEFAULT_COUNTRY_CODE") or "+91"
    if not re.fullmatch(r"\+[1-9]\d{0,3}", country_code):
        raise ValueError(
            "SMS_DEFAULT_COUNTRY_CODE must be an international calling code, such as +91."
        )
    if not re.fullmatch(r"\d{10}", mobile):
        raise ValueError("Mobile number must contain exactly 10 digits.")
    return f"{country_code}{mobile}"


def _smtp_settings() -> dict[str, str | bool]:
    username = _environment_value("SMTP_USER")
    password = _environment_value("SMTP_PASSWORD")
    host = _environment_value("SMTP_HOST") or "smtp.gmail.com"
    sender = _environment_value("SMTP_FROM_EMAIL") or username
    has_credentials = _is_real_setting(username) and _is_real_setting(password)
    if not _is_real_setting(sender):
        sender = username
    port = _environment_value("SMTP_PORT") or "587"
    try:
        valid_port = 1 <= int(port) <= 65535
    except ValueError:
        valid_port = False
    valid_sender = bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", sender))
    valid_host = _is_real_setting(host)
    return {
        "host": host,
        "sender": sender,
        "username": username,
        "password": password,
        "port": port,
        "configured": has_credentials and valid_sender and valid_host and valid_port,
    }


def _sns_settings() -> dict[str, str | bool]:
    region = _environment_value("AWS_REGION", "AWS_DEFAULT_REGION")
    country_code = _environment_value("SMS_DEFAULT_COUNTRY_CODE") or "+91"
    return {
        "region": region,
        "country_code": country_code,
        "configured": _is_real_setting(region)
        and bool(re.fullmatch(r"\+[1-9]\d{0,3}", country_code)),
    }


def get_notification_configuration() -> dict[str, bool]:
    smtp = _smtp_settings()
    sns = _sns_settings()
    return {
        "emailConfigured": bool(smtp["configured"]),
        "smsConfigured": bool(sns["configured"]),
    }


def _login_time_text(login_time: datetime) -> str:
    ist = timezone(timedelta(hours=5, minutes=30), name="IST")
    if login_time.tzinfo is None:
        login_time = login_time.astimezone()
    return login_time.astimezone(ist).strftime("%d %b %Y, %I:%M %p IST")


def _send_confirmation_email(
    recipient_email: str,
    timestamp: datetime,
    action: Literal["Registration", "Login"],
) -> bool:
    settings = _smtp_settings()
    if not settings["configured"]:
        logger.info("%s email skipped because SMTP credentials are not configured.", action)
        return False

    try:
        port = int(str(settings["port"]))
        if not 1 <= port <= 65535:
            raise ValueError

        formatted_time = _login_time_text(timestamp)
        message = EmailMessage()
        message["Subject"] = f"{action} Confirmation - Database Management System"
        message["From"] = str(settings["sender"])
        message["To"] = recipient_email
        message.set_content(
            f"{action} confirmation\n\n"
            f"Your account {action.lower()} was recorded on {formatted_time}."
        )

        with smtplib.SMTP(
            str(settings["host"]), port, timeout=10
        ) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            smtp.login(str(settings["username"]), str(settings["password"]))
            refused = smtp.send_message(message)
        if recipient_email in refused:
            logger.warning("SMTP server refused the %s email recipient.", action.lower())
            return False
        logger.info("%s confirmation email accepted by SMTP.", action)
        return True
    except (OSError, smtplib.SMTPException, ValueError) as exc:
        reason = str(exc).strip() or type(exc).__name__
        logger.warning("SMTP %s email delivery failed: %s", action.lower(), reason)
        return False


def send_registration_email(recipient_email: str, registered_at: datetime) -> bool:
    return _send_confirmation_email(recipient_email, registered_at, "Registration")


def send_login_email(recipient_email: str, logged_in_at: datetime) -> bool:
    return _send_confirmation_email(recipient_email, logged_in_at, "Login")


def send_login_sms(
    phone_number: str,
    login_time: datetime,
    role: LoginRole = "User",
    email: str = "",
    event: Literal["login", "registration"] = "login",
) -> NotificationResult:
    settings = _sns_settings()
    if not settings["configured"]:
        return _result(
            configured=False,
            sent=False,
            message=(
                "SMS notification is not configured. Set AWS_REGION and configure "
                "AWS credentials for the SNS Publish permission."
            ),
        )
    country_code = str(settings["country_code"])
    if not re.fullmatch(r"\+[1-9]\d{0,3}", country_code):
        return _result(
            configured=False,
            sent=False,
            message="SMS_DEFAULT_COUNTRY_CODE must use international format, such as +91.",
        )
    if re.fullmatch(r"\d{10}", phone_number):
        to_number = f"{country_code}{phone_number}"
    elif re.fullmatch(r"\+[1-9]\d{7,14}", phone_number):
        to_number = phone_number
    else:
        return _result(
            configured=True,
            sent=False,
            message="The account does not have a valid registered mobile number.",
        )

    event_text = (
        f"was created as {role} on {_login_time_text(login_time)}."
        if event == "registration"
        else (
            f"was accessed as {role} on {_login_time_text(login_time)}. "
            "If this wasn't you, secure your account."
        )
    )
    body = (
        f"{'Registration successful' if event == 'registration' else 'Login successful'}: "
        f"Your Database Management System account ({email}) {event_text}"
    )
    try:
        sns_client = boto3.client(
            "sns",
            region_name=str(settings["region"]),
            config=Config(
                connect_timeout=10,
                read_timeout=10,
                retries={"total_max_attempts": 1},
            ),
        )
        response = sns_client.publish(
            PhoneNumber=to_number,
            Message=body,
        )
        if not response.get("MessageId"):
            logger.warning("AWS SNS did not return a message ID for the %s alert.", event)
            return _result(
                configured=True,
                sent=False,
                message="AWS SNS did not confirm acceptance of the SMS alert.",
            )
        logger.info("%s alert SMS accepted by AWS SNS for %s.", event.title(), to_number)
        return _result(
            configured=True,
            sent=True,
            message=f"{event.title()} alert accepted by AWS SNS for delivery.",
        )
    except (BotoCoreError, ClientError, OSError, ValueError) as exc:
        reason = str(exc).strip() or type(exc).__name__
        logger.warning("AWS SNS %s alert delivery failed: %s", event, reason)
        return _result(
            configured=True,
            sent=False,
            message=f"AWS SNS delivery failed: {reason}",
        )


def send_registration_notifications(
    email: str, phone_number: str, role: LoginRole
) -> dict[str, NotificationResult]:
    login_time = datetime.now().astimezone()
    email_sent = send_registration_email(email, login_time)
    email_configured = bool(_smtp_settings()["configured"])
    return {
        "email": _result(
            configured=email_configured,
            sent=email_sent,
            message=(
                "Registration confirmation email accepted."
                if email_sent
                else "Registration confirmation email was not sent."
            ),
        ),
        "sms": send_login_sms(
            phone_number,
            login_time,
            role=role,
            email=email,
            event="registration",
        ),
    }
