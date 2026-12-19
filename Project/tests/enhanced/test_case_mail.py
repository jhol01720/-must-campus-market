"""Isolated delivery boundary. C owns the case event and chooses the recipient."""

import sqlite3
import smtplib
import pytest
from concurrent.futures import ThreadPoolExecutor
from email import message_from_bytes
from test_campus_architecture import LOOPBACK, SERVER
from transaction_support import Server


@pytest.mark.parametrize(("failure", "first_state"), [
    ("connect", "failed"),
    ("starttls", "failed"),
    ("login", "failed"),
    ("rcpt", "failed"),
    ("data", "failed"),
    ("lost_acceptance", "unconfirmed"),
    ("rejected_body", "failed"),
    ("quit", "sent"),
])
def test_smtp_phase_controls_retry(tmp_path, monkeypatch, failure, first_state):
    """Exercise the real SMTP envelope/data code against an in-process socket double."""
    from gateway.case_mail import CaseMailer

    database = tmp_path / "mail.sqlite3"
    with Server(SERVER, tmp_path, extra_args=(*LOOPBACK, "--database", database)):
        pass
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO identity(email,uid) VALUES('test.s@student.must.edu.mo',22)")
        db.execute("INSERT INTO case_mail(event_id,recipient) VALUES('47',22)")
    monkeypatch.setenv("MCM_SMTP_HOST", "isolated.invalid")
    monkeypatch.setenv("MCM_SMTP_FROM", "cases@example.invalid")
    monkeypatch.setenv("MCM_SMTP_STARTTLS", "1")
    monkeypatch.setenv("MCM_SMTP_USER", "fixture")
    monkeypatch.setenv("MCM_SMTP_PASSWORD", "fixture")
    failing = True
    accepted = []
    transmitted = []

    def interrupt(phase):
        if failing and failure == phase:
            raise TimeoutError(f"SMTP fixture lost reply at {phase}")

    class Socket:
        response = b"220 ready\r\n"

        def makefile(self, mode):
            return self

        def readline(self, limit):
            return self.response

        def close(self):
            pass

        def sendall(self, data):
            if data.endswith(b"\r\n.\r\n"):
                message = message_from_bytes(data)
                transmitted.append(message["Message-ID"])
                if failing and failure == "rejected_body":
                    self.response = b"451 try later\r\n"
                    return
                accepted.append(message["Message-ID"])
                interrupt("lost_acceptance")
            else:
                command = data.split()[0].decode().lower()
                if failing and failure == command == "quit":
                    self.response = b"421 closing\r\n"
                    return
                interrupt(command)
                if command == "data":
                    self.response = b"354 send contents\r\n"
                    return
                if command == "quit":
                    self.response = b"221 closing\r\n"
                    return
            self.response = b"250 OK\r\n"

    def connect(smtp, host, port, timeout):
        interrupt("connect")
        return Socket()

    monkeypatch.setattr(smtplib.SMTP, "_get_socket", connect)
    monkeypatch.setattr(smtplib.SMTP, "starttls", lambda self, **kw: interrupt("starttls"))
    monkeypatch.setattr(smtplib.SMTP, "login", lambda self, *args: interrupt("login"))
    assert CaseMailer(database, clock=lambda: 1000).step()
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT state FROM case_mail").fetchone() == (first_state,)
    failing = False
    worker = CaseMailer(database, clock=lambda: 2000)
    assert worker.step() is (first_state == "failed")
    assert not worker.step()
    assert len(accepted) == len(set(transmitted)) == 1
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT state,attempts FROM case_mail").fetchone() == (
            ("sent", 2) if first_state == "failed" else (first_state, 1)
        )


def test_case_mail_uses_verified_recipient_and_retries_without_duplicate(tmp_path):
    dbfile = tmp_path / "mail.sqlite3"
    with Server(SERVER, tmp_path, extra_args=(*LOOPBACK, "--database", dbfile)):
        pass
    with sqlite3.connect(dbfile) as db:
        db.executescript("""
            INSERT INTO identity(email,uid) VALUES ('test.s@student.must.edu.mo',22),('test.a@student.must.edu.mo',23);
        """)
    # The worker processes the same durable schema as a newly opened campus DB.
    from gateway.case_mail import CaseMailer

    clock = [1000]
    deliveries = []
    attempts = []

    def deliver(message):
        attempts.append(message["Message-ID"])
        if len(attempts) == 1:
            raise ConnectionRefusedError("mailbox offline")
        deliveries.append(message_from_bytes(message.as_bytes()))

    worker = CaseMailer(dbfile, deliver, clock=lambda: clock[0])
    with sqlite3.connect(dbfile) as db:
        for _ in range(2):
            db.execute(
                "INSERT OR IGNORE INTO case_mail(event_id,recipient) VALUES('17',22)"
            )
    assert worker.step()
    with sqlite3.connect(dbfile) as db:
        assert db.execute("SELECT state,attempts FROM case_mail").fetchone() == (
            "failed",
            1,
        )
    assert not worker.step()
    clock[0] += 1000
    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(lambda _: worker.step(), range(2))) == 1
    assert [m["To"] for m in deliveries] == ["test.s@student.must.edu.mo"]
    assert len(set(attempts)) == 1
    with sqlite3.connect(dbfile) as db:
        assert db.execute("SELECT state,attempts FROM case_mail").fetchone() == (
            "sent",
            2,
        )
    assert not CaseMailer(dbfile, deliver, clock=lambda: clock[0]).step()


@pytest.mark.asyncio
async def test_case_badge_counts_only_recipients_unread_events(tmp_path):
    from test_campus_architecture import Campus, listing, post, success

    env = Campus(tmp_path)
    async with env.run():
        seller, reporter, other = [
            await env.sign_in(n) for n in ("seller", "reporter", "other")
        ]
        item = success(await post(seller, "/items", listing()))
        success(
            await post(
                reporter,
                "/incidents",
                {"item_id": item["item_id"], "fact_key": "标示不清", "note": "请核对"},
            )
        )
        path = "/api/case-notices/unread"
        assert success(await seller.get(path)) == {"count": 1}
        assert success(await other.get(path)) == {"count": 0}
        event = success(await seller.get("/api/case-notices"))["notices"][0]["event_id"]
        success(await post(seller, f"/case-notices/{event}/read"))
        assert success(await seller.get(path)) == {"count": 0}


def test_mail_lost_acceptance_reply_and_interrupted_delivery_are_not_sent_twice(
    tmp_path,
):
    import smtplib
    from gateway.case_mail import CaseMailer

    database = tmp_path / "mail.sqlite3"
    with Server(SERVER, tmp_path, extra_args=(*LOOPBACK, "--database", database)):
        pass
    with sqlite3.connect(database) as db:
        db.execute(
            "INSERT INTO identity(email,uid) VALUES('test.s@student.must.edu.mo',22)"
        )
        db.execute("INSERT INTO case_mail(event_id,recipient) VALUES('31',22)")
        db.execute(
            "INSERT INTO case_mail(event_id,recipient,state,attempts,next_attempt) VALUES('32',22,'sending',1,500)"
        )
    envelopes = []

    def deliver(message):
        envelopes.append(message["Message-ID"])
        raise smtplib.SMTPServerDisconnected("accepted, reply lost")

    worker = CaseMailer(database, deliver, clock=lambda: 1000)
    assert worker.step()
    restarted = CaseMailer(database, deliver, clock=lambda: 9999)
    restarted.step()
    assert not restarted.step()
    assert len(envelopes) == 1
    with sqlite3.connect(database) as db:
        assert db.execute(
            "SELECT DISTINCT state,attempts FROM case_mail"
        ).fetchall() == [("unconfirmed", 1)]
