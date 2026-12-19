"""Private, best-effort UDP invalidation for one verified receiver per campus session."""

import asyncio
from contextlib import closing
from dataclasses import dataclass
import os
import secrets
import socket
import sqlite3
import time

from fastapi import HTTPException


@dataclass
class Subscription:
    session: object
    trade: int
    version: int
    expires: float
    challenge: bytes
    address: tuple | None = None
    active: bool = False
    last_challenge: float = 0

    def live(self):
        return not self.session.peer.closed and time.monotonic() < self.expires


class MeetingHints(asyncio.DatagramProtocol):
    def __init__(self, database):
        self.database = database
        self.subscriptions = {}
        self.transport = None
        self.poller = None
        self.lock = asyncio.Lock()

    async def subscribe(self, session, trade, version):
        async with self.lock:
            if self.transport is None:
                try:
                    host = os.getenv("MCM_MEETING_UDP_HOST", "127.0.0.1")
                    port = int(os.getenv("MCM_MEETING_UDP_PORT", "0"))
                    (
                        self.transport,
                        _,
                    ) = await asyncio.get_running_loop().create_datagram_endpoint(
                        lambda: self, local_addr=(host, port), family=socket.AF_INET
                    )
                except (OSError, ValueError, OverflowError) as exc:
                    raise HTTPException(503, "定向通知暂不可用，仍可刷新订单") from exc
                self.poller = asyncio.create_task(self.poll())
            self.subscriptions = {
                k: v
                for k, v in self.subscriptions.items()
                if v.live() and v.session is not session
            }
            token = secrets.token_bytes(24)
            self.subscriptions[token] = Subscription(
                session, trade, version, time.monotonic() + 600, secrets.token_bytes(24)
            )
            return {
                "token": token.hex(),
                "port": self.transport.get_extra_info("sockname")[1],
                "expires_in": 600,
            }

    def datagram_received(self, data, addr):
        # The HTTP API never accepts a target address. Challenge only the source of a
        # token-bearing, equal-sized request. Lock the address after successful echo.
        if len(data) == 27 and data[:3] == b"M7S":
            entry = self.subscriptions.get(data[3:])
            if (
                entry
                and entry.live()
                and not entry.active
                and time.monotonic() - entry.last_challenge >= 0.2
            ):
                if entry.address != addr:
                    entry.challenge = secrets.token_bytes(24)
                entry.address = addr
                entry.last_challenge = time.monotonic()
                self.transport.sendto(b"M7C" + entry.challenge, addr)
        elif len(data) == 51 and data[:3] == b"M7A":
            entry = self.subscriptions.get(data[3:27])
            if (
                entry
                and entry.live()
                and entry.address == addr
                and secrets.compare_digest(data[27:], entry.challenge)
            ):
                entry.active = True
                self.transport.sendto(b"M7K" + entry.challenge, addr)

    def versions(self, trades):
        with closing(
            sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True, timeout=1)
        ) as db:
            slots = ",".join("?" for _ in trades)
            return dict(
                db.execute(
                    f"SELECT trade,version FROM meeting WHERE trade IN ({slots})",
                    trades,
                )
            )

    async def poll(self):
        # Public course UDP stays silent on private writes. Watch committed revisions
        # in the same store, including revisions written by a native TCP participant.
        while True:
            await asyncio.sleep(0.5)
            self.subscriptions = {
                k: v for k, v in self.subscriptions.items() if v.live()
            }
            trades = list({v.trade for v in self.subscriptions.values() if v.active})
            if not trades:
                continue
            try:
                versions = await asyncio.to_thread(self.versions, trades)
            except sqlite3.Error:
                continue
            for entry in self.subscriptions.values():
                current = versions.get(entry.trade, 0)
                if entry.active and entry.live() and current > entry.version:
                    entry.version = current
                    self.transport.sendto(
                        b"M7H" + entry.challenge + secrets.token_bytes(8), entry.address
                    )

    async def close(self):
        if self.poller:
            self.poller.cancel()
            await asyncio.gather(self.poller, return_exceptions=True)
        if self.transport:
            self.transport.close()
        self.transport = self.poller = None
        self.subscriptions.clear()
