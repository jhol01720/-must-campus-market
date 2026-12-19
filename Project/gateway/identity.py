"""Student email challenges shared by the web gateway and native client."""

import hashlib
import hmac
import re
import secrets
import smtplib
import sqlite3
import ssl
import time
from contextlib import closing, suppress
from email.message import EmailMessage
from pathlib import Path

from fastapi import HTTPException

from . import passwords
from .smtp_config import settings as mail_settings

STUDENT = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}@student\.must\.edu\.mo", re.ASCII)
TEST_ADDRESS = re.compile(r"test\.stu[a-z][0-9]{0,3}@student\.must\.edu\.mo", re.ASCII)
NAME = re.compile(r"[a-zA-Z0-9_-]{1,15}", re.ASCII)


class SMTPDeliveryUnconfirmed(OSError):
    """The message body may have reached the server without a definitive reply."""


class _TrackBodyRequest:
    # smtplib sends the message bytes only after receiving 354 for DATA.
    body_requested = False

    def getreply(self):
        code, reply = super().getreply()
        if code == 354:
            self.body_requested = True
        return code, reply


class _SMTP(_TrackBodyRequest, smtplib.SMTP):
    pass


class _SMTP_SSL(_TrackBodyRequest, smtplib.SMTP_SSL):
    pass


def send_mail(address, code, purpose):
    message = EmailMessage()
    message["To"] = address
    action = {
        "reset": "重置密码",
        "register": "注册",
        "login": "登录",
        "staff": "管理员登录",
    }[purpose]
    message["Subject"] = f"MUST 校园集市{action}验证码"
    message.set_content(f"本次验证码为 {code}，5 分钟内有效。请勿转发。")
    deliver_message(message)


def deliver_message(message):
    config = mail_settings()
    host = config.get("HOST")
    sender = config.get("FROM")
    if not host or not sender:
        raise RuntimeError("尚未配置校园集市发信服务")
    message["From"] = sender
    username = config.get("USER")
    password = config.get("PASSWORD")
    if username and not password:
        raise RuntimeError("尚未填写发信邮箱的 SMTP 授权码")
    port = int(config.get("PORT", "465"))
    context = ssl.create_default_context()
    smtp = None
    try:
        if config.get("STARTTLS") == "1":
            smtp = _SMTP(host, port, timeout=10)
            smtp.starttls(context=context)
        else:
            smtp = _SMTP_SSL(host, port, timeout=10, context=context)
        if username:
            smtp.login(username, password)
        smtp.send_message(message)
    except smtplib.SMTPRecipientsRefused:
        # Preserve the recipient-specific reply from the RCPT command.
        raise
    except OSError as exc:
        if smtp is None or not smtp.body_requested:
            raise RuntimeError("SMTP 在提交邮件正文前失败") from exc
        if (
            isinstance(exc, smtplib.SMTPResponseException)
            and 400 <= exc.smtp_code < 600
        ):
            raise
        raise SMTPDeliveryUnconfirmed("SMTP 未确认接收邮件正文") from exc
    else:
        # send_message has received the final 250. Closing cannot undo acceptance.
        with suppress(OSError):
            smtp.quit()
    finally:
        if smtp is not None:
            with suppress(OSError):
                smtp.close()


class StudentIdentity:
    test_mode = False

    def __init__(self, database, deliver=send_mail, clock=time.time):
        self.database = Path(database).resolve()
        self.deliver = deliver
        self.clock = clock
        self.staff_ids = set()
        self.staff_emails = {}

    def connect(self):
        # C initializes the business database first. Never create an independent identity store.
        db = sqlite3.connect(self.database.as_uri() + "?mode=rw", uri=True, timeout=3)
        try:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS challenge(id TEXT PRIMARY KEY,email TEXT,name TEXT,purpose TEXT,
                    digest BLOB,expires INTEGER,attempts INTEGER DEFAULT 0);
                CREATE UNIQUE INDEX IF NOT EXISTS active_challenge ON challenge(email,purpose);
                CREATE TABLE IF NOT EXISTS mail_rate(email TEXT,source TEXT,at INTEGER);
                CREATE INDEX IF NOT EXISTS recent_mail ON mail_rate(at);
                CREATE TABLE IF NOT EXISTS auth_secret(id INTEGER PRIMARY KEY,secret BLOB);
                INSERT OR IGNORE INTO auth_secret VALUES(1,randomblob(32));
            """)
            db.executescript(passwords.SCHEMA)
        except BaseException:
            db.close()
            raise
        return db

    @staticmethod
    def digest(db, ident, code):
        key = db.execute("SELECT secret FROM auth_secret WHERE id=1").fetchone()[0]
        return hmac.digest(key, (ident + code).encode(), "sha256")

    def validate_address(self, email):
        if not STUDENT.fullmatch(email):
            raise HTTPException(422, "请使用 @student.must.edu.mo 学生邮箱")
        if self.test_mode and not TEST_ADDRESS.fullmatch(email):
            raise HTTPException(
                422, "测试环境请使用模拟邮箱，例如 test.stuF@student.must.edu.mo"
            )
        if not self.test_mode and TEST_ADDRESS.fullmatch(email):
            raise HTTPException(422, "模拟邮箱仅可在测试环境使用")

    def issue(self, address, name, purpose, source):
        email = address.strip().lower()
        if purpose == "staff" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            raise HTTPException(422, "请填写管理员邮箱")
        if purpose != "staff" or self.test_mode or TEST_ADDRESS.fullmatch(email):
            self.validate_address(email)
        if purpose not in ("register", "login", "reset", "bind", "staff"):
            raise HTTPException(422, "验证码用途无效")
        if purpose in ("register", "bind") and not NAME.fullmatch(name):
            raise HTTPException(422, "昵称须为 1–15 位字母、数字、下划线或短横线")
        if purpose == "register" and name.lower() == email.split("@")[0]:
            raise HTTPException(
                422, "请取一个与学号不同的站内昵称（1–15 位字母、数字、下划线或短横线）"
            )
        now = int(self.clock())
        ident = secrets.token_urlsafe(24)
        code = f"{secrets.randbelow(1_000_000):06d}"
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM mail_rate WHERE at<=?", (now - 3600,))
            db.execute("DELETE FROM challenge WHERE expires<=?", (now,))
            db.execute("DELETE FROM ticket WHERE expires<=?", (now,))
            address_key = "staff:" + email if purpose == "staff" else email
            count, first, last = db.execute(
                "SELECT count(*),min(at),max(at) FROM mail_rate WHERE email=?",
                (address_key,),
            ).fetchone()
            per_source, oldest = db.execute(
                "SELECT count(*),min(at) FROM mail_rate WHERE source=?", (source,)
            ).fetchone()
            wait = max(
                last + 60 - now if last is not None else 0,
                first + 3600 - now if count >= 6 else 0,
                oldest + 3600 - now if per_source >= 60 else 0,
            )
            if wait > 0:
                raise HTTPException(
                    429,
                    f"请在 {wait} 秒后重新获取验证码",
                    headers={"Retry-After": str(wait)},
                )
            db.execute(
                "INSERT INTO mail_rate VALUES(?,?,?)", (address_key, source, now)
            )
            destination = email
            if purpose == "staff" and email in self.staff_emails:
                account = db.execute(
                    "SELECT name,uid,email FROM identity WHERE uid=?",
                    (self.staff_emails[email],),
                ).fetchone()
            else:
                account = db.execute(
                    "SELECT name,uid,email FROM identity WHERE email=?", (email,)
                ).fetchone()
            if purpose == "staff":
                if not account or account[1] not in self.staff_ids:
                    raise HTTPException(403, "该邮箱未获管理员授权")
                email = account[2]
            allowed = (
                purpose in ("login", "reset", "staff") and account is not None
            ) or (purpose in ("bind", "register") and account is None)
            if self.test_mode and not allowed:
                raise HTTPException(
                    409,
                    "此模拟邮箱已注册，请直接登录" if account else "此模拟邮箱尚未注册",
                )
            if allowed:
                name = account[0] if purpose in ("login", "reset", "staff") else name
                db.execute(
                    "INSERT OR REPLACE INTO challenge VALUES(?,?,?,?,?,?,0)",
                    (
                        ident,
                        email,
                        name,
                        purpose,
                        self.digest(db, ident, code),
                        now + 300,
                    ),
                )
        if allowed:
            try:
                self.deliver(destination, code, purpose)
            except Exception as exc:
                with closing(self.connect()) as db, db:
                    db.execute("DELETE FROM challenge WHERE id=?", (ident,))
                if isinstance(exc, smtplib.SMTPRecipientsRefused):
                    status, reply = exc.recipients.get(destination, (0, b""))
                    if 500 <= status < 600 and reply.split()[:1] == [b"5.1.1"]:
                        raise HTTPException(
                            422, "该学生邮箱不存在，请核对邮箱地址"
                        ) from None
                raise HTTPException(503, "验证码邮件暂时无法发送，请稍后重试") from None
        return {
            "challenge_id": ident,
            **({"test_code": code} if self.test_mode and allowed else {}),
        }

    @staticmethod
    def public_name(db, email, legacy_name):
        if legacy_name.lower() != email.split("@")[0]:
            return legacy_name
        while True:
            alias = "m_" + secrets.token_hex(6)
            if not db.execute(
                "SELECT 1 FROM identity WHERE name=? UNION ALL SELECT 1 FROM legacy_account WHERE name=?",
                (alias, alias),
            ).fetchone():
                return alias

    @staticmethod
    def _ticket(db, email, name, purpose, now, pair=None):
        token = secrets.token_hex(15)
        digest = hashlib.sha256(token.encode()).digest()
        db.execute("DELETE FROM ticket WHERE expires<=?", (now,))
        db.execute(
            "INSERT INTO ticket VALUES(?,?,?,?,?)",
            (digest, email, name, purpose, now + 60),
        )
        if pair is not None:
            db.execute("INSERT INTO pending_password VALUES(?,?,?)", (digest, *pair))
        return name, token

    def password_ticket(self, address, password, source):
        email = address.strip().lower()
        self.validate_address(email)
        with closing(self.connect()) as db, db:
            passwords.check_password(db, email, password, source, int(self.clock()))
            row = db.execute(
                "SELECT name,uid FROM identity WHERE email=?", (email,)
            ).fetchone()
            if not row or row[1] in self.staff_ids:
                raise HTTPException(403, "请通过管理员入口登录")
            return self._ticket(db, email, row[0], "login", int(self.clock()))

    def _student(self, db, uid):
        row = db.execute("SELECT email FROM identity WHERE uid=?", (uid,)).fetchone()
        if not row or uid in self.staff_ids:
            raise HTTPException(403, "仅适用于学生账号")
        return row[0]

    def has_password(self, uid):
        with closing(self.connect()) as db:
            return passwords.credentials(db, self._student(db, uid)) is not None

    def change_password(self, uid, current, new, source):
        with closing(self.connect()) as db, db:
            email = self._student(db, uid)
            if passwords.credentials(db, email):
                if not current:
                    raise HTTPException(403, "请输入当前密码")
                pair = passwords.make_password(new)
                passwords.check_password(
                    db, email, current, source, int(self.clock()), changing=True
                )
            else:
                pair = passwords.make_password(new)
                db.execute("BEGIN IMMEDIATE")
                if passwords.credentials(db, email):
                    raise HTTPException(409, "已设置密码，请刷新后重试")
            passwords.replace_password(db, email, pair)

    def verify(self, ident, code, purpose, legacy_password=None, *, password=None):
        # Historical snapshot migration is only used offline. Neither API accepts bind.
        if purpose not in ("login", "register", "staff", "reset", "bind"):
            raise HTTPException(422, "验证码用途无效")
        if purpose in ("register", "reset") and not password:
            raise HTTPException(422, "请设置集市密码")
        with closing(self.connect()) as db, db:

            def active_challenge():
                return db.execute(
                    "SELECT email,name,digest,attempts FROM challenge WHERE id=? AND purpose=? AND expires>? AND attempts<5",
                    (ident, purpose, int(self.clock())),
                ).fetchone()

            def matches(row):
                return row is not None and hmac.compare_digest(
                    row[2], self.digest(db, ident, code)
                )

            pair = None
            if purpose in ("register", "reset") and matches(active_challenge()):
                pair = passwords.make_password(password)
            legacy = None
            if purpose == "bind":
                # Only a verified mailbox can trigger PBKDF2. Do the expensive work before the write lock.
                row = active_challenge()
                if matches(row) and legacy_password and len(legacy_password) <= 31:
                    legacy = db.execute(
                        "SELECT name,uid,salt,verifier FROM legacy_account WHERE name=?",
                        (row[1],),
                    ).fetchone()
                    salt = legacy[2] if legacy else bytes(16)
                    calculated = hashlib.pbkdf2_hmac(
                        "sha256", legacy_password.encode(), salt, 600000
                    )
                    if not legacy or not hmac.compare_digest(calculated, legacy[3]):
                        legacy = None

            db.execute("BEGIN IMMEDIATE")
            row = active_challenge()
            if matches(row):
                email, name = row[:2]
                if purpose == "bind" and legacy:
                    # A concurrent bind to either uid or email must never move an existing identity.
                    name = self.public_name(db, email, legacy[0])
                    bound = db.execute(
                        """INSERT OR IGNORE INTO identity(email,name,uid)
                           SELECT ?,?,uid FROM legacy_account WHERE uid=? AND verifier=?""",
                        (email, name, legacy[1], legacy[3]),
                    ).rowcount
                    if bound:
                        db.execute(
                            "DELETE FROM legacy_account WHERE uid=?", (legacy[1],)
                        )
                    else:
                        legacy = None
                if purpose != "bind" or legacy:
                    db.execute("DELETE FROM challenge WHERE id=?", (ident,))
                    if purpose == "reset":
                        account = db.execute(
                            "SELECT uid FROM identity WHERE email=?", (email,)
                        ).fetchone()
                        if not account or account[0] in self.staff_ids:
                            raise HTTPException(403, "仅适用于学生账号")
                        passwords.replace_password(db, email, pair)
                        return account[0]
                    return self._ticket(
                        db,
                        email,
                        name,
                        "register" if purpose == "register" else "login",
                        int(self.clock()),
                        pair,
                    )
            if row:
                db.execute(
                    "UPDATE challenge SET attempts=attempts+1 WHERE id=?", (ident,)
                )
        if row and row[3] >= 4:
            raise HTTPException(401, "验证码已连续输错 5 次，请重新获取验证码")
        raise HTTPException(401, "验证失败，请核对验证码及账号资料，或重新获取验证码")
