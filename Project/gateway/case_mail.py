"""Deliver generic case notices to the verified address for the event recipient."""

import asyncio
from contextlib import closing
from email.message import EmailMessage
import hashlib
import logging
import sqlite3
import smtplib
import time

from .identity import SMTPDeliveryUnconfirmed, deliver_message

log = logging.getLogger(__name__)


class CaseMailer:
    def __init__(self, database, deliver=deliver_message, clock=time.time):
        self.database = database
        self.deliver = deliver
        self.clock = clock

    def connect(self):
        return sqlite3.connect(self.database.as_uri() + "?mode=rw", uri=True, timeout=3)

    def step(self):
        now = int(self.clock())
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # The previous process could have stopped after SMTP accepted the message.
            db.execute(
                "UPDATE case_mail SET state='unconfirmed' WHERE state='sending' AND next_attempt<=?",
                (now,),
            )
            row = db.execute(
                """
                SELECT m.event_id,m.recipient,m.attempts,i.email FROM case_mail m
                LEFT JOIN identity i ON i.uid=m.recipient
                WHERE m.state IN('queued','failed') AND m.next_attempt<=?
                ORDER BY m.next_attempt,m.rowid LIMIT 1
            """,
                (now,),
            ).fetchone()
            if not row:
                return False
            event, recipient, attempts, address = row
            db.execute(
                """UPDATE case_mail SET state='sending',attempts=attempts+1,next_attempt=?
                          WHERE event_id=? AND recipient=?""",
                (now + 300, event, recipient),
            )
        message = EmailMessage()
        digest = hashlib.sha256(f"{event}/{recipient}".encode()).hexdigest()
        message["Message-ID"] = f"<{digest}@campus-market.local>"
        message["Subject"] = "MUST 校园集市 · 案件动态"
        message.set_content(
            "你参与的案件有新动态，请登录 MUST 校园集市，打开站内通知查看。"
        )
        try:
            if not address:
                raise ValueError("recipient has no verified address")
            message["To"] = address
            self.deliver(message)
            state = "sent"
        except (SMTPDeliveryUnconfirmed, smtplib.SMTPServerDisconnected, TimeoutError, ConnectionResetError):
            state = "unconfirmed"
        except (OSError, ValueError, RuntimeError):
            state = "failed"
        with closing(self.connect()) as db, db:
            db.execute(
                """UPDATE case_mail SET state=?,next_attempt=? WHERE event_id=?
                          AND recipient=? AND attempts=? AND state='sending'""",
                (
                    state,
                    now + min(3600, 30 * 2 ** min(attempts, 7)),
                    event,
                    recipient,
                    attempts + 1,
                ),
            )
        return True

    async def run(self):
        while True:
            try:
                if await asyncio.to_thread(self.step):
                    continue
            except sqlite3.Error:
                log.warning("案件邮件队列暂不可读")
            await asyncio.sleep(2)
