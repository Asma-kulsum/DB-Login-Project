import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models import User
from notifications import get_notification_configuration
from schemas import SQLQueryRequest, SQLQueryResponse, WorkspaceTablesResponse
from tokens import get_current_user

router = APIRouter(prefix="/workspace", tags=["SQL workspace"])
WORKSPACES_DIR = Path(
    os.getenv("WORKSPACES_DIR", str(Path(__file__).resolve().parent / "workspaces"))
)
_ALLOWED_STARTS = {"SELECT", "CREATE", "ALTER", "DROP", "INSERT", "UPDATE", "DELETE"}
_MAX_WORKSPACE_SIZE_BYTES = 5 * 1024 * 1024
_MAX_RESULT_ROWS = 200
_QUERY_TIMEOUT_SECONDS = 2
_BLOCKED_SQLITE_ACTIONS = {
    sqlite3.SQLITE_ATTACH,
    sqlite3.SQLITE_DETACH,
    sqlite3.SQLITE_PRAGMA,
    sqlite3.SQLITE_TRANSACTION,
}
_SAFE_SQLITE_FUNCTIONS = {
    "abs",
    "avg",
    "char",
    "coalesce",
    "concat",
    "concat_ws",
    "count",
    "date",
    "datetime",
    "glob",
    "group_concat",
    "hex",
    "ifnull",
    "instr",
    "julianday",
    "length",
    "likelihood",
    "like",
    "likely",
    "lower",
    "ltrim",
    "max",
    "min",
    "nullif",
    "printf",
    "quote",
    "replace",
    "round",
    "rtrim",
    "sign",
    "soundex",
    "strftime",
    "time",
    "sqlite_compileoption_get",
    "sqlite_compileoption_used",
    "sqlite_source_id",
    "sqlite_version",
    "substr",
    "substring",
    "sum",
    "total",
    "trim",
    "typeof",
    "unicode",
    "unixepoch",
    "unlikely",
    "upper",
}
_ALLOWED_SQLITE_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_INSERT,
    sqlite3.SQLITE_UPDATE,
    sqlite3.SQLITE_DELETE,
    sqlite3.SQLITE_CREATE_TABLE,
    sqlite3.SQLITE_ALTER_TABLE,
    sqlite3.SQLITE_DROP_TABLE,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_FUNCTION,
}


def workspace_database_path(user_id: int) -> Path:
    if user_id < 1:
        raise ValueError("A valid user ID is required.")
    return WORKSPACES_DIR / f"user_{user_id}.db"


def _open_workspace(user_id: int) -> sqlite3.Connection:
    WORKSPACES_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        workspace_database_path(user_id),
        timeout=5,
        isolation_level=None,
    )
    page_size = connection.execute("PRAGMA page_size").fetchone()[0]
    max_pages = _MAX_WORKSPACE_SIZE_BYTES // page_size
    connection.execute(f"PRAGMA max_page_count = {max_pages}")

    def authorize(
        action: int,
        argument_one: str | None,
        argument_two: str | None,
        _database: str | None,
        _trigger: str | None,
    ) -> int:
        if action in _BLOCKED_SQLITE_ACTIONS:
            return sqlite3.SQLITE_DENY
        if action == sqlite3.SQLITE_FUNCTION:
            function_name = (argument_two or argument_one or "").lower()
            return (
                sqlite3.SQLITE_OK
                if function_name in _SAFE_SQLITE_FUNCTIONS
                else sqlite3.SQLITE_DENY
            )
        if action in _ALLOWED_SQLITE_ACTIONS:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    connection.set_authorizer(authorize)
    return connection


def _strip_sql_comments(statement: str) -> str:
    cleaned: list[str] = []
    quote: str | None = None
    index = 0

    while index < len(statement):
        character = statement[index]
        if quote is not None:
            cleaned.append(character)
            if character == quote:
                if index + 1 < len(statement) and statement[index + 1] == quote:
                    cleaned.append(statement[index + 1])
                    index += 2
                    continue
                quote = None
            index += 1
            continue

        if character in {"'", '"', "`"}:
            quote = character
            cleaned.append(character)
            index += 1
        elif character == "[":
            quote = "]"
            cleaned.append(character)
            index += 1
        elif statement.startswith("--", index):
            newline = statement.find("\n", index + 2)
            if newline == -1:
                cleaned.append(" ")
                break
            cleaned.append("\n")
            index = newline + 1
        elif statement.startswith("/*", index):
            comment_end = statement.find("*/", index + 2)
            if comment_end == -1:
                cleaned.append(" ")
                break
            cleaned.append(" ")
            index = comment_end + 2
        else:
            cleaned.append(character)
            index += 1

    return "".join(cleaned)


def _has_multiple_statements(statement: str) -> bool:
    quote: str | None = None
    separator_seen = False
    index = 0

    while index < len(statement):
        character = statement[index]
        if quote is None and separator_seen and not character.isspace():
            return True
        if quote is not None:
            if character == quote:
                if index + 1 < len(statement) and statement[index + 1] == quote:
                    index += 2
                    continue
                quote = None
        elif character in {"'", '"', "`"}:
            quote = character
        elif character == "[":
            quote = "]"
        elif character == ";":
            separator_seen = True
        index += 1

    return False


def _check_workspace_size(user_id: int) -> None:
    database_path = workspace_database_path(user_id)
    if (
        database_path.exists()
        and database_path.stat().st_size > _MAX_WORKSPACE_SIZE_BYTES
    ):
        raise ValueError("Workspace database exceeds the 5 MB storage limit.")


def list_user_tables(user_id: int) -> list[str]:
    with closing(_open_workspace(user_id)) as connection:
        rows = connection.execute(
            "SELECT name FROM sqlite_master "
            "WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
    return [row[0] for row in rows]


def _json_value(value: Any) -> Any:
    if isinstance(value, bytes):
        return {"blob_hex": value.hex()}
    return value


def execute_user_sql(user_id: int, statement: str) -> SQLQueryResponse:
    stripped_statement = _strip_sql_comments(statement).strip()
    if _has_multiple_statements(stripped_statement):
        raise ValueError("Only one SQL statement is allowed.")
    match = re.match(r"([A-Za-z]+)", stripped_statement)
    if match is None or match.group(1).upper() not in _ALLOWED_STARTS:
        raise ValueError(
            "Use one SELECT, CREATE, ALTER, DROP, INSERT, UPDATE, or DELETE statement."
        )
    if match.group(1).upper() != "SELECT":
        _check_workspace_size(user_id)

    deadline = time.monotonic() + _QUERY_TIMEOUT_SECONDS
    with closing(_open_workspace(user_id)) as connection:
        connection.set_progress_handler(
            lambda: int(time.monotonic() >= deadline), 1000
        )
        try:
            cursor = connection.execute(stripped_statement)
            if cursor.description:
                columns = [column[0] for column in cursor.description]
                result_rows = cursor.fetchmany(_MAX_RESULT_ROWS + 1)
                truncated = len(result_rows) > _MAX_RESULT_ROWS
                rows = [
                    [_json_value(value) for value in row]
                    for row in result_rows[:_MAX_RESULT_ROWS]
                ]
                connection.commit()
                message = f"Query returned {len(rows)} row(s)."
                if truncated:
                    message += f" Showing the first {_MAX_RESULT_ROWS} rows."
                return SQLQueryResponse(
                    message=message,
                    columns=columns,
                    rows=rows,
                    row_count=len(rows),
                    truncated=truncated,
                )

            affected_rows = max(cursor.rowcount, 0)
            connection.commit()
            return SQLQueryResponse(
                message=f"Statement completed. {affected_rows} row(s) affected.",
                columns=[],
                rows=[],
                row_count=affected_rows,
                truncated=False,
            )
        except sqlite3.Error as exc:
            connection.rollback()
            if "full" in str(exc).lower():
                raise ValueError(
                    "Workspace database exceeds the 5 MB storage limit."
                ) from exc
            raise


@router.get("/tables", response_model=WorkspaceTablesResponse)
def get_workspace_tables(
    current_user: User = Depends(get_current_user),
) -> WorkspaceTablesResponse:
    return WorkspaceTablesResponse(tables=list_user_tables(current_user.id))


@router.get("/notification-status")
def get_workspace_notification_status(
    _current_user: User = Depends(get_current_user),
) -> dict[str, bool]:
    return get_notification_configuration()


@router.post("/query", response_model=SQLQueryResponse)
def run_workspace_query(
    payload: SQLQueryRequest,
    current_user: User = Depends(get_current_user),
) -> SQLQueryResponse:
    try:
        return execute_user_sql(current_user.id, payload.sql)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except sqlite3.Error as exc:
        raise HTTPException(status_code=400, detail=f"SQL error: {exc}") from exc
