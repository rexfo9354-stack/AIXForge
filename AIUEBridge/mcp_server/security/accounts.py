"""本地账号与会话。密码只存 PBKDF2 摘要，会话只存令牌哈希。"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import time
from typing import Any

from observability.errors import AppError
from security.access import Principal
from storage.db import Database

_USERNAME = re.compile(r"[A-Za-z0-9_.-]{1,32}")
_ROLES = frozenset({"admin", "operator", "viewer"})
_PBKDF2_ROUNDS = 200_000


def _hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, _PBKDF2_ROUNDS)
    return f"pbkdf2_sha256${_PBKDF2_ROUNDS}${salt.hex()}${digest.hex()}"


def _password_matches(password: str, stored: str) -> bool:
    try:
        algorithm, rounds_text, salt_hex, digest_hex = stored.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        rounds = int(rounds_text)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds)
    return hmac.compare_digest(actual, expected)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class AccountService:
    def __init__(self, db: Database, *, session_ttl_seconds: int) -> None:
        self.db = db
        self.session_ttl_seconds = int(session_ttl_seconds)

    def has_users(self) -> bool:
        with self.db.cursor() as conn:
            row = conn.execute("SELECT 1 FROM users LIMIT 1").fetchone()
        return row is not None

    def ensure_bootstrap(self, username: str, password: str) -> None:
        username = username.strip()
        if not username:
            return
        if self._row(username) is not None:
            return
        self.create_user(username, password, "admin")

    def create_user(self, username: str, password: str, role: str) -> dict[str, Any]:
        username = username.strip()
        if not _USERNAME.fullmatch(username):
            raise AppError(400, "VALIDATION_ERROR", "用户名只能包含字母、数字、点、下划线和短横线，最长 32")
        if role not in _ROLES:
            raise AppError(400, "VALIDATION_ERROR", "角色必须是 admin、operator 或 viewer")
        if len(password) < 8:
            raise AppError(400, "VALIDATION_ERROR", "密码至少 8 位")
        now = time.time()
        try:
            with self.db.cursor() as conn:
                conn.execute(
                    """
                    INSERT INTO users (username, password_hash, role, disabled, created_at, updated_at)
                    VALUES (?, ?, ?, 0, ?, ?)
                    """,
                    (username, _hash_password(password), role, now, now),
                )
                conn.commit()
        except sqlite3.IntegrityError as exc:
            raise AppError(409, "USER_EXISTS", f"用户已存在: {username}") from exc
        return {"username": username, "role": role, "disabled": False}

    def list_users(self) -> list[dict[str, Any]]:
        with self.db.cursor() as conn:
            rows = conn.execute(
                "SELECT username, role, disabled, created_at FROM users ORDER BY username"
            ).fetchall()
        return [
            {
                "username": row["username"],
                "role": row["role"],
                "disabled": bool(row["disabled"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]

    def set_user(self, username: str, *, role: str | None = None, disabled: bool | None = None) -> dict[str, Any]:
        row = self._row(username)
        if row is None:
            raise AppError(404, "USER_NOT_FOUND", f"用户不存在: {username}")
        next_role = role if role is not None else row["role"]
        if next_role not in _ROLES:
            raise AppError(400, "VALIDATION_ERROR", "角色必须是 admin、operator 或 viewer")
        next_disabled = int(row["disabled"] if disabled is None else disabled)
        with self.db.cursor() as conn:
            conn.execute(
                "UPDATE users SET role = ?, disabled = ?, updated_at = ? WHERE username = ?",
                (next_role, next_disabled, time.time(), username),
            )
            if next_disabled:
                conn.execute("DELETE FROM auth_sessions WHERE username = ?", (username,))
            conn.commit()
        return {"username": username, "role": next_role, "disabled": bool(next_disabled)}

    def login(self, username: str, password: str) -> dict[str, Any]:
        row = self._row(username.strip())
        if row is None or row["disabled"] or not _password_matches(password, row["password_hash"]):
            raise AppError(401, "UNAUTHORIZED", "用户名或密码错误")
        token = secrets.token_urlsafe(32)
        now = time.time()
        expires = now + self.session_ttl_seconds
        with self.db.cursor() as conn:
            conn.execute(
                """
                INSERT INTO auth_sessions (token_hash, username, expires_at, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (_token_hash(token), row["username"], expires, now),
            )
            conn.commit()
        return {
            "token": token,
            "token_type": "bearer",
            "username": row["username"],
            "role": row["role"],
            "expires_at": expires,
        }

    def logout(self, token: str) -> None:
        if not token:
            return
        with self.db.cursor() as conn:
            conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (_token_hash(token),))
            conn.commit()

    def principal_from_token(self, token: str) -> Principal | None:
        if not token:
            return None
        now = time.time()
        with self.db.cursor() as conn:
            row = conn.execute(
                """
                SELECT s.username, s.expires_at, u.role, u.disabled
                FROM auth_sessions s
                JOIN users u ON u.username = s.username
                WHERE s.token_hash = ?
                """,
                (_token_hash(token),),
            ).fetchone()
            if row is None:
                return None
            if row["disabled"] or float(row["expires_at"]) <= now:
                conn.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (_token_hash(token),))
                conn.commit()
                return None
        return Principal(row["username"], row["role"], "session")

    def _row(self, username: str) -> sqlite3.Row | None:
        with self.db.cursor() as conn:
            return conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
