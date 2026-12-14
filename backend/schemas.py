import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class RegisterRequest(BaseModel):
    email: EmailStr
    mobile: str = Field(min_length=10, max_length=10)
    password: str = Field(min_length=8)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.lower()

    @field_validator("mobile")
    @classmethod
    def validate_mobile(cls, value: str) -> str:
        if not re.fullmatch(r"\d{10}", value):
            raise ValueError("Mobile number must contain exactly 10 digits.")
        return value

    @field_validator("password")
    @classmethod
    def validate_password_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Password cannot be empty.")
        return value


class LoginRequest(BaseModel):
    identifier: str = Field(min_length=1)
    password: str = Field(min_length=1)

    @field_validator("identifier")
    @classmethod
    def validate_identifier(cls, value: str) -> str:
        value = value.strip()
        if not value.strip():
            raise ValueError("Email or mobile number cannot be empty.")
        is_email = re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value)
        is_mobile = re.fullmatch(r"\d{10}", value)
        if not is_email and not is_mobile:
            raise ValueError("Enter a valid email address or 10-digit mobile number.")
        return value.lower() if is_email else value

    @field_validator("password")
    @classmethod
    def validate_password_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Password cannot be empty.")
        return value


class LoginChannelStatus(BaseModel):
    configured: bool
    sent: bool = Field(
        description="True only after the configured provider accepts the alert."
    )
    status: str
    message: str


class LoginNotificationStatus(BaseModel):
    email: LoginChannelStatus
    sms: LoginChannelStatus


class MessageResponse(BaseModel):
    message: str
    registered_at: datetime
    notifications: LoginNotificationStatus


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    message: str
    id: int
    email: EmailStr
    mobile: str
    phone_number: str | None = None
    role: Literal["user", "admin"]
    created_at: datetime
    notifications: LoginNotificationStatus


class LoginResponse(UserResponse):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    logged_in_at: datetime


class AdminUserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    mobile: str
    role: Literal["user", "admin"]
    last_login_at: datetime | None
    login_count: int


class RoleUpdateRequest(BaseModel):
    role: Literal["user", "admin"]


class SQLQueryRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=20_000)

    @field_validator("sql")
    @classmethod
    def validate_sql_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("SQL statement cannot be empty.")
        return value


class SQLQueryResponse(BaseModel):
    message: str
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool


class WorkspaceTablesResponse(BaseModel):
    tables: list[str]
