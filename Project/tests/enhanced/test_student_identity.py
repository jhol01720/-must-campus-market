"""Student authentication with a local test outbox. No SMTP connections."""

import hashlib
import os
import pty
import re
import select
import queue
import smtplib
import socket
import sqlite3
import struct
import subprocess
import sys
import termios
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi import HTTPException

from gateway.app import create_app
from gateway.identity import StudentIdentity
from transaction_support import Server, text_field

ROOT = Path(__file__).resolve().parents[2]
EMAIL = "s000000@student.must.edu.mo"
PASSWORD = "fixture-old-password"
SERVER = ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server")


@pytest.fixture
def identity(tmp_path):
    db = tmp_path / "campus.sqlite3"
    with sqlite3.connect(db) as connection:
        connection.executescript("""
            CREATE TABLE identity(email TEXT PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE, uid INTEGER UNIQUE);
            CREATE TABLE ticket(digest BLOB PRIMARY KEY,email TEXT,name TEXT,purpose TEXT,expires INTEGER);
            CREATE TABLE legacy_account(name TEXT PRIMARY KEY COLLATE NOCASE,uid INTEGER UNIQUE,salt BLOB,verifier BLOB);
        """)
        salt = bytes(range(16))
        connection.execute(
            "INSERT INTO legacy_account VALUES(?,?,?,?)",
            (
                "OldBook",
                22,
                salt,
                hashlib.pbkdf2_hmac("sha256", PASSWORD.encode(), salt, 600000),
            ),
        )
    mail = []
    now = [10000]
    return (
        StudentIdentity(db, lambda *data: mail.append(data), lambda: now[0]),
        mail,
        now,
    )


def test_domain_and_public_alias(identity):
    auth, mail, _ = identity
    for address, alias in [
        (EMAIL + ".invalid", "Book"),
        ("user@must.edu.mo", "Book"),
        (EMAIL.upper(), "S000000"),
    ]:
        with pytest.raises(HTTPException) as error:
            auth.issue(address, alias, "register", "source")
        assert error.value.status_code == 422
    assert not mail


def test_challenge_is_single_use_across_concurrent_consumers(identity):
    auth, mail, _ = identity
    challenge = auth.issue(EMAIL.upper(), "Book", "register", "source")["challenge_id"]
    address, code, purpose = mail.pop()
    assert (address, purpose) == (EMAIL, "register")
    with pytest.raises(HTTPException):
        auth.verify(challenge, code, "login")

    def verify():
        try:
            return auth.verify(challenge, code, "register", password=PASSWORD)[1]
        except HTTPException as exc:
            assert exc.status_code == 401

    with ThreadPoolExecutor(4) as pool:
        tokens = [token for token in pool.map(lambda _: verify(), range(4)) if token]
    assert len(tokens) == 1
    with sqlite3.connect(auth.database) as db:
        assert (
            db.execute("SELECT digest FROM ticket").fetchone()[0]
            == hashlib.sha256(tokens[0].encode()).digest()
        )


def test_challenge_expires_at_five_minutes_and_resend_is_limited(identity):
    auth, mail, now = identity
    challenge = auth.issue(EMAIL, "Book", "register", "source")["challenge_id"]
    with pytest.raises(HTTPException) as limited:
        auth.issue(EMAIL.upper(), "Book", "register", "other-source")
    assert limited.value.status_code == 429
    now[0] += 300
    with pytest.raises(HTTPException) as expired:
        auth.verify(challenge, mail[0][1], "register", password=PASSWORD)
    assert expired.value.status_code == 401
    assert len(mail) == 1


def test_bind_counts_bad_password_and_bad_code_without_taking_account(identity):
    auth, mail, now = identity
    challenge = auth.issue(EMAIL, "oldbook", "bind", "source")["challenge_id"]
    assert len(mail) == 1
    code = mail[0][1]
    wrong_code = "000001" if code == "000000" else "000000"
    for bad_code, bad_secret in (
        [(wrong_code, PASSWORD)] * 3 + [(code, "incorrect")] * 2 + [(code, PASSWORD)]
    ):
        with pytest.raises(HTTPException) as denied:
            auth.verify(challenge, bad_code, "bind", legacy_password=bad_secret)
        assert denied.value.status_code == 401
    with sqlite3.connect(auth.database) as db:
        assert db.execute("SELECT count(*) FROM identity").fetchone() == (0,)
        assert db.execute("SELECT count(*) FROM ticket").fetchone() == (0,)
    now[0] += 60
    challenge = auth.issue(EMAIL, "oldbook", "bind", "source")["challenge_id"]
    alias, ticket = auth.verify(
        challenge, mail[-1][1], "bind", legacy_password=PASSWORD
    )
    assert alias == "OldBook"
    with sqlite3.connect(auth.database) as db:
        assert db.execute("SELECT email,name,uid FROM identity").fetchone() == (
            EMAIL,
            "OldBook",
            22,
        )
        assert db.execute("SELECT name,purpose FROM ticket").fetchone() == (
            "OldBook",
            "login",
        )
        assert not db.execute("SELECT 1 FROM legacy_account").fetchone()


@pytest.fixture
def campus(tmp_path, request):
    # Migrate a real MCMS snapshot with an already-owned item.
    directory = tmp_path / "old"
    with Server(SERVER, directory) as old:
        peer = old.peer()
        credentials = text_field(getattr(request, "param", "OldBook"), 16) + text_field(
            PASSWORD, 32
        )
        peer.call(0x60, credentials)
        _, uid = struct.unpack("!II", peer.call(1, credentials))
        assert uid == peer.post(title="legacy-book").seller_id
    db = tmp_path / "campus.sqlite3"
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    command = [
        str(SERVER),
        str(port),
        "--bind-host",
        "127.0.0.1",
        "--snapshot",
        str(old.snapshot),
        "--database",
        str(db),
        "--no-udp",
    ]
    with subprocess.Popen(
        command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE
    ) as core:
        try:
            deadline = time.monotonic() + 5
            while True:
                if core.poll() is not None:
                    pytest.fail(f"C service stopped: {core.stderr.read()!r}")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                        break
                except OSError:
                    if time.monotonic() > deadline:
                        pytest.fail("C service readiness timed out")
                    time.sleep(0.02)
            now = [int(time.time())]
            outbox = queue.Queue()
            identity = StudentIdentity(
                db, lambda *data: outbox.put(data), lambda: now[0]
            )
            app = create_app(
                port=port, identity=identity, media_root=tmp_path / "media"
            )
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                url = f"http://127.0.0.1:{sock.getsockname()[1]}"
                server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
                thread = threading.Thread(
                    target=server.run, kwargs={"sockets": [sock]}, daemon=True
                )
                thread.start()
                try:
                    deadline = time.monotonic() + 5
                    while not server.started:
                        assert thread.is_alive() and time.monotonic() < deadline
                        time.sleep(0.02)
                    yield url, port, outbox, now, db, uid
                finally:
                    server.should_exit = True
                    thread.join(5)
                    assert not thread.is_alive()
        finally:
            core.terminate()
            core.wait(timeout=5)


def run_student(campus, purpose, nickname="", commands="status\nquit\n"):
    url, port, outbox, _, _, _ = campus
    launcher = ROOT / "scripts/student_cli.py"
    assert launcher.is_file(), "Student CLI entry point is missing"
    env = {
        **os.environ,
        "MCM_GATEWAY_URL": url,
        "MCM_C_HOST": "127.0.0.1",
        "MCM_C_PORT": str(port),
    }
    with subprocess.Popen(
        [sys.executable, str(launcher), purpose],
        env=env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as proc:
        try:
            proc.stdin.write(EMAIL + "\n" + (nickname + "\n" if nickname else ""))
            proc.stdin.flush()
            address, code, intent = outbox.get(timeout=6)
            assert (address, intent) == (EMAIL, purpose)
            output, _ = proc.communicate(
                code + "\n" + ((PASSWORD + "\n") * 2 if purpose == "register" else "") + commands,
                timeout=8,
            )
            assert proc.returncode == 0, output
            assert code not in output and PASSWORD not in output and EMAIL not in output
            return output
        finally:
            if proc.poll() is None:
                proc.kill()


def test_native_cli_register_then_login_and_reject_ticket_replay(campus):
    url, port, outbox, now, db, _ = campus
    output = run_student(campus, "register", "NewBook")
    with sqlite3.connect(db) as conn:
        (uid,) = conn.execute(
            "SELECT uid FROM identity WHERE email=?", (EMAIL,)
        ).fetchone()
    assert "authenticated=1" in output and f"user_id={uid}" in output
    now[0] += 61
    assert f"user_id={uid}" in run_student(campus, "login")
    now[0] += 61
    with httpx.Client(base_url=url, headers={"x-mcm-client": "cli"}) as api:
        challenge = api.post(
            "/api/auth/challenges", json={"email": EMAIL, "purpose": "login"}
        ).json()
        _, code, _ = outbox.get(timeout=2)
        response = api.post(
            "/api/auth/cli-ticket", json={**challenge, "code": code, "purpose": "login"}
        )
        assert response.status_code == 200
        ticket = response.json()["ticket"]

    def use():
        return subprocess.run(
            [
                str(ROOT / os.getenv("MCM_TEST_CLIENT", "bin/mcm-client")),
                "127.0.0.1",
                str(port),
            ],
            input=f"login\nNewBook\n{ticket}\nquit\n",
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout

    assert "LOGIN_OK" in use() and "LOGIN_ERROR" in use()
    now[0] += 61
    with httpx.Client(base_url=url, headers={"x-mcm-client": "web"}) as web:
        challenge = web.post(
            "/api/auth/challenges", json={"email": EMAIL, "purpose": "login"}
        ).json()
        _, code, _ = outbox.get(timeout=2)
        assert (
            web.post(
                "/api/auth/verify", json={**challenge, "code": code, "purpose": "login"}
            ).status_code
            == 200
        )
        assert web.get("/api/me").json() == {"user_id": uid, "username": "NewBook"}
        assert web.post("/api/logout").is_success
    now[0] += 61
    with httpx.Client(base_url=url, headers={"x-mcm-client": "cli"}) as api:
        challenge = api.post(
            "/api/auth/challenges", json={"email": EMAIL, "purpose": "login"}
        ).json()
        _, code, _ = outbox.get(timeout=2)
        ticket = api.post(
            "/api/auth/cli-ticket", json={**challenge, "code": code, "purpose": "login"}
        ).json()["ticket"]
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE ticket SET expires=unixepoch()")
    assert "LOGIN_ERROR" in use()


def migrate_offline(campus, name):
    _, _, _, now, db, _ = campus
    mail = []
    auth = StudentIdentity(db, lambda *args: mail.append(args), lambda: now[0])
    challenge = auth.issue(EMAIL, name, "bind", "fixture")
    auth.verify(challenge["challenge_id"], mail[0][1], "bind", PASSWORD)
    now[0] += 61


def test_native_cli_reads_migrated_account_and_its_item(campus):
    url, port, outbox, now, db, old_uid = campus
    native = str(ROOT / os.getenv("MCM_TEST_CLIENT", "bin/mcm-client"))
    for name, secret in [("OldBook", PASSWORD), ("user1", "test123")]:
        denied = subprocess.run(
            [native, "127.0.0.1", str(port)],
            input=f"login\n{name}\n{secret}\nquit\n",
            capture_output=True,
            text=True,
            timeout=5,
        )
        assert "LOGIN_ERROR" in denied.stdout and "LOGIN_OK" not in denied.stdout
    with httpx.Client(base_url=url, headers={"x-mcm-client": "web"}) as api:
        challenge = api.post(
            "/api/auth/challenges",
            json={"email": EMAIL, "username": "OldBook", "purpose": "register"},
        ).json()
        _, code, _ = outbox.get(timeout=2)
        denied = api.post(
            "/api/auth/verify", json={**challenge, "code": code, "purpose": "register", "password":PASSWORD}
        )
        assert denied.status_code == 409
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT count(*) FROM identity").fetchone() == (0,)
    now[0] += 61
    migrate_offline(campus, "oldbook")
    output = run_student(campus, "login", "", "items\nstatus\nquit\n")
    assert "legacy-book" in output and f"seller_id={old_uid}" in output
    assert "authenticated=1" in output and f"user_id={old_uid}" in output


@pytest.mark.parametrize("campus", ["S000000"], indirect=True)
def test_migrated_student_number_gets_private_alias_for_native_and_web(campus):
    url, _, outbox, now, db, owner = campus
    migrate_offline(campus, "S000000")
    output = run_student(campus, "login", "", "items\nquit\n")
    assert "legacy-book" in output
    with sqlite3.connect(db) as conn:
        alias, uid = conn.execute(
            "SELECT name,uid FROM identity WHERE email=?", (EMAIL,)
        ).fetchone()
    assert uid == owner and "s000000" not in alias.lower()
    now[0] += 60
    with httpx.Client(base_url=url, headers={"x-mcm-client": "web"}) as web:
        challenge = web.post(
            "/api/auth/challenges", json={"email": EMAIL, "purpose": "login"}
        ).json()
        _, code, _ = outbox.get(timeout=2)
        result = web.post(
            "/api/auth/verify", json={**challenge, "code": code, "purpose": "login"}
        )
        assert result.json() == {"username": alias, "user_id": owner}


def test_hourly_limits_cover_mailbox_and_source(identity):
    auth, mail, now = identity
    for _ in range(6):
        auth.issue(EMAIL, "Book", "register", "mailbox-client")
        now[0] += 60
    with pytest.raises(HTTPException) as excessive:
        auth.issue(EMAIL, "Book", "register", "different-client")
    assert excessive.value.status_code == 429
    for index in range(60):
        auth.issue(
            f"s{index}@student.must.edu.mo", "NewBook", "register", "shared-client"
        )
    with pytest.raises(HTTPException) as excessive:
        auth.issue("more@student.must.edu.mo", "NewBook", "register", "shared-client")
    assert excessive.value.status_code == 429 and len(mail) == 66
    now[0] += 3600
    auth.issue(EMAIL, "Book", "register", "shared-client")
    assert len(mail) == 67


def test_failed_mail_delivery_revokes_challenge(identity):
    auth, _, _ = identity

    def unavailable(*_):
        raise OSError("test transport failure")

    auth.deliver = unavailable
    with pytest.raises(HTTPException) as error:
        auth.issue(EMAIL, "Book", "register", "test")
    assert error.value.status_code == 503
    with sqlite3.connect(auth.database) as db:
        assert not db.execute("SELECT 1 FROM challenge").fetchone()
        assert not db.execute("SELECT 1 FROM ticket").fetchone()


def test_local_sender_profile_reloaded_after_configuration(tmp_path, monkeypatch):
    import json
    from gateway import identity as mailer, smtp_config

    local = tmp_path / ".env.smtp.json"
    monkeypatch.setattr(smtp_config, "LOCAL_FILE", local)
    for key in smtp_config.KEYS:
        monkeypatch.delenv("MCM_SMTP_" + key, raising=False)
    sender = "sender@example.invalid"
    local.write_text(json.dumps({"HOST": "smtp.example.invalid", "USER": sender, "FROM": sender}))
    deliveries = []

    class Mailbox:
        def __init__(self, host, port, **options):
            assert (host, port) == ("smtp.example.invalid", 465)
            assert options["context"].check_hostname

        def login(self, user, password):
            assert (user, password) == (sender, "fixture")

        def send_message(self, message):
            deliveries.append((str(message["From"]), str(message["To"])))

        def quit(self):
            pass

        def close(self):
            pass

    monkeypatch.setattr(mailer, "_SMTP_SSL", Mailbox)
    with pytest.raises(RuntimeError, match="授权码"):
        mailer.send_mail(EMAIL, "123456", "register")
    monkeypatch.setattr(smtp_config, "getpass", lambda prompt: "fixture")
    smtp_config.configure_password()
    assert local.stat().st_mode & 0o777 == 0o600
    mailer.send_mail(EMAIL, "123456", "register")
    assert deliveries == [(sender, EMAIL)]
    monkeypatch.setenv("MCM_SMTP_HOST", "another.example.invalid")
    assert "PASSWORD" not in smtp_config.settings()


@pytest.mark.parametrize(
    ("status", "reply", "expected"),
    [(550, b"5.1.1 Unknown recipient", 422),
     (550, b"5.7.1 Policy restriction", 503),
     (450, b"4.1.1 Temporarily unavailable", 503),
     (550, b"5.1.10 Other delivery failure", 503)],
)
def test_recipient_error_during_verification_email(identity, monkeypatch, status, reply, expected):
    from gateway import identity as mailer

    class RejectRecipient:
        body_requested = False

        def send_message(self, message):
            raise smtplib.SMTPRecipientsRefused({message["To"]: (status, reply)})

        def close(self):
            pass

    monkeypatch.setenv("MCM_SMTP_HOST", "smtp.example.invalid")
    monkeypatch.setenv("MCM_SMTP_FROM", "sender@example.invalid")
    monkeypatch.delenv("MCM_SMTP_USER", raising=False)
    monkeypatch.delenv("MCM_SMTP_STARTTLS", raising=False)
    monkeypatch.setattr(mailer, "_SMTP_SSL", lambda *a, **kw: RejectRecipient())
    auth, _, _ = identity
    auth.deliver = mailer.send_mail
    with pytest.raises(HTTPException) as error:
        auth.issue(EMAIL, "Book", "register", "test")
    assert error.value.status_code == expected
    assert ("邮箱不存在" in error.value.detail) == (expected == 422)
    with sqlite3.connect(auth.database) as db:
        assert not db.execute("SELECT 1 FROM challenge").fetchone()


def test_terminal_hides_otp_and_registration_password_and_native_argv(campus):
    url, port, mail, _, _, _ = campus
    master, slave = pty.openpty()
    transcript = bytearray()

    def wait_for(text):
        deadline = time.monotonic() + 5
        while text.encode() not in transcript:
            remaining = deadline - time.monotonic()
            assert remaining > 0 and select.select([master], [], [], remaining)[0]
            transcript.extend(os.read(master, 8192))

    try:
        with subprocess.Popen(
            [sys.executable, str(ROOT / "scripts/student_cli.py"), "register"],
            env={
                **os.environ,
                "MCM_GATEWAY_URL": url,
                "MCM_C_PORT": str(port),
                "MCM_C_HOST": "127.0.0.1",
            },
            stdin=slave,
            stdout=slave,
            stderr=slave,
            start_new_session=True,
        ) as child:
            try:
                wait_for("学生邮箱")
                os.write(master, (EMAIL + "\n").encode())
                wait_for("站内昵称")
                os.write(master, b"NewBook\n")
                _, code, _ = mail.get(timeout=5)
                wait_for("邮箱验证码")
                assert not (termios.tcgetattr(slave)[3] & termios.ECHO)
                os.write(master, (code + "\n").encode())
                wait_for("集市密码")
                assert not (termios.tcgetattr(slave)[3] & termios.ECHO)
                os.write(master, (PASSWORD + "\n").encode())
                wait_for("确认密码")
                assert not (termios.tcgetattr(slave)[3] & termios.ECHO)
                os.write(master, (PASSWORD + "\n").encode())
                wait_for("LOGIN_OK")
                args = subprocess.check_output(
                    ["ps", "-ww", "-p", str(child.pid), "-o", "command="], text=True
                )
                assert (
                    "--ticket-fd" in args and EMAIL not in args and PASSWORD not in args
                )
                assert not re.search(r"\b[0-9a-f]{30}\b", args)
                assert (
                    code.encode() not in transcript
                    and PASSWORD.encode() not in transcript
                )
                assert not re.search(rb"\b[0-9a-f]{30}\b", transcript)
                os.write(master, b"quit\n")
                assert child.wait(timeout=5) == 0
            finally:
                if child.poll() is None:
                    child.kill()
    finally:
        os.close(master)
        os.close(slave)


def assert_campus_refuses_file(database):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with subprocess.Popen(
        [
            str(SERVER),
            str(port),
            "--bind-host",
            "127.0.0.1",
            "--database",
            str(database),
            "--snapshot",
            str(database.parent / "empty.snapshot"),
            "--no-udp",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    ) as second:
        try:
            try:
                _, error = second.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                pytest.fail("another C server was allowed to own this database")
            assert second.returncode != 0 and error
        finally:
            if second.poll() is None:
                second.terminate()


def test_no_second_writer_through_database_symlink(campus, tmp_path):
    _, _, _, _, database, _ = campus
    alias = tmp_path / "alias.sqlite3"
    alias.symlink_to(database)
    assert_campus_refuses_file(alias)
    # Rejecting the duplicate leaves the first process and its WAL usable.
    assert "LOGIN_OK" in run_student(campus, "register", "KeepWorking")


def test_database_with_two_hardlink_names_is_refused(tmp_path):
    database = tmp_path / "store.sqlite3"
    database.touch()
    alias = tmp_path / "hardlink.sqlite3"
    os.link(database, alias)
    assert_campus_refuses_file(alias)
    assert not (tmp_path / "hardlink.sqlite3-wal").exists()


def test_registration_ticket_is_never_a_snapshot_password(campus, tmp_path):
    from types import SimpleNamespace
    from transaction_support import Peer

    _, port, _, _, database, old_uid = campus
    token = "ab" * 15
    with sqlite3.connect(database) as db:
        db.execute(
            "INSERT INTO ticket VALUES(?,?,?,?,unixepoch()+60)",
            (hashlib.sha256(token.encode()).digest(), EMAIL, "NoPassword", "register"),
        )
    credentials = text_field("NoPassword", 16) + text_field(token, 32)
    peer = Peer(SimpleNamespace(port=port))
    try:
        _, uid = struct.unpack("!II", peer.call(1, credentials))
        assert uid == old_uid + 1
    finally:
        peer.close()
    with sqlite3.connect(database) as db:
        (snapshot,) = db.execute("SELECT body FROM core WHERE id=1").fetchone()
    restored = tmp_path / "restored"
    restored.mkdir()
    (restored / "market.snapshot").write_bytes(snapshot)
    with Server(SERVER, restored) as course:
        probe = course.peer()
        probe.call(1, credentials, status=1004)
        legacy = text_field("OldBook", 16) + text_field(PASSWORD, 32)
        assert struct.unpack("!II", probe.call(1, legacy))[1] == old_uid
    # v5 keeps the account slot and uses zero salt + zero verifier for passwordless records.
    assert snapshot[-64:-48] == text_field("NoPassword", 16)
    assert snapshot[-48:] == bytes(48)


def test_student_cli_refuses_remote_native_tcp_before_requesting_credentials():
    process = subprocess.run(
        [sys.executable, str(ROOT / "scripts/student_cli.py"), "login"],
        env={
            **os.environ,
            "MCM_C_HOST": "192.0.2.1",
            "MCM_GATEWAY_URL": "https://gateway.invalid",
        },
        input="",
        capture_output=True,
        text=True,
        timeout=3,
    )
    assert process.returncode != 0 and "SSH" in process.stderr and not process.stdout
