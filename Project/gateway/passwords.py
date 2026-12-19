"""Passwords belong to verified email identities. The C client only sees a one-use ticket."""

import hashlib
import hmac
import secrets

from fastapi import HTTPException

LOCK_SECONDS = 2 * 60 * 60
WINDOW_SECONDS = 5 * 60
MAX_ERRORS = 5

SCHEMA = """
CREATE TABLE IF NOT EXISTS student_password(
    email TEXT PRIMARY KEY REFERENCES identity(email),salt BLOB NOT NULL,verifier BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS pending_password(
    digest BLOB PRIMARY KEY,salt BLOB NOT NULL,verifier BLOB NOT NULL);
CREATE TRIGGER IF NOT EXISTS expire_pending_password AFTER DELETE ON ticket
    WHEN OLD.purpose='register' BEGIN DELETE FROM pending_password WHERE digest=OLD.digest; END;
CREATE TABLE IF NOT EXISTS password_attempt(email TEXT,source TEXT,at INTEGER);
CREATE TABLE IF NOT EXISTS password_lock(email TEXT PRIMARY KEY,until INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS password_window ON password_attempt(at);
"""


def derive(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000)


def make_password(password):
    if not password or not 8 <= len(password) <= 128 or not password.strip():
        raise HTTPException(422, "集市密码需为 8–128 个字符，不能全为空格")
    salt = secrets.token_bytes(16)
    return salt, derive(password, salt)


def credentials(db, email):
    return db.execute(
        "SELECT salt,verifier FROM student_password WHERE email=?", (email,)
    ).fetchone()


def retry_error(wait, *, status=429):
    return HTTPException(
        status,
        f"密码尝试次数过多，约 {(wait + 59) // 60} 分钟后可再试。也可以用验证码登录，或点「忘记密码？」重设密码。",
        headers={"Retry-After": str(wait)},
    )


def check_password(db, email, password, source, now, *, changing=False):
    # Reserve an attempt before doing expensive work. Concurrent requests share the limit.
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM password_lock WHERE until<=?", (now,))
        lock = db.execute(
            "SELECT until FROM password_lock WHERE email=?", (email,)
        ).fetchone()
        if lock:
            raise retry_error(lock[0] - now)
        db.execute("DELETE FROM password_attempt WHERE at<=?", (now - WINDOW_SECONDS,))
        count = db.execute(
            "SELECT count(*) FROM password_attempt WHERE email=?", (email,)
        ).fetchone()[0]
        if count >= MAX_ERRORS:
            # The last permitted check is still running. It may yet succeed.
            raise retry_error(1)
        per_source, first = db.execute(
            "SELECT count(*),min(at) FROM password_attempt WHERE source=?", (source,)
        ).fetchone()
        if per_source >= 60:
            raise retry_error(first + WINDOW_SECONDS - now)
        row = credentials(db, email)
        db.execute("INSERT INTO password_attempt VALUES(?,?,?)", (email, source, now))
    salt, expected = row or (bytes(16), bytes(32))
    actual = derive(password, salt)
    if not hmac.compare_digest(actual, expected) or not row:
        if count == MAX_ERRORS - 1:
            # A reset or valid concurrent login may already have cleared these attempts.
            with db:
                locked = db.execute(
                    """INSERT OR IGNORE INTO password_lock(email,until)
                       SELECT ?,? WHERE (SELECT count(*) FROM password_attempt WHERE email=?) >= ?""",
                    (email, now + LOCK_SECONDS, email, MAX_ERRORS),
                ).rowcount
            if locked:
                raise retry_error(LOCK_SECONDS, status=403 if changing else 401)
        if changing:
            raise HTTPException(403, "当前密码不正确")
        raise HTTPException(401, "邮箱或密码不正确，也可使用验证码登录")
    # Caller holds this lock through ticket issuance or replacement.
    db.execute("BEGIN IMMEDIATE")
    if credentials(db, email) != row:
        raise HTTPException(409, "密码已更改，请重新操作")
    db.execute("DELETE FROM password_attempt WHERE email=?", (email,))
    db.execute("DELETE FROM password_lock WHERE email=?", (email,))


def replace_password(db, email, pair):
    db.execute("INSERT OR REPLACE INTO student_password VALUES(?,?,?)", (email, *pair))
    for table in ("password_attempt", "password_lock", "challenge", "ticket"):
        db.execute(f"DELETE FROM {table} WHERE email=?", (email,))
