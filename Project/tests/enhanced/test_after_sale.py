"""The same conversation, agreed remedy and actual fulfillment survive retries independently."""

import hashlib
import os
import sqlite3
import struct
import time
from pathlib import Path

import pytest
from gateway.protocol import Peer, MarketError, field
from native_upload import async_upload_ref
from transaction_support import Server

ROOT = Path(__file__).resolve().parents[2]


async def participant(port, db, name):
    # Isolate the TCP case protocol. The separate identity suite exercises email delivery.
    token = os.urandom(15).hex()
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO ticket VALUES(?,?,?,?,?)",
            (
                hashlib.sha256(token.encode()).digest(),
                f"{name}@student.must.edu.mo",
                name,
                "register",
                int(time.time()) + 60,
            ),
        )
    return await Peer.connect("127.0.0.1", port, name, token)


@pytest.mark.asyncio
async def test_remedy_needs_other_party_and_two_fulfillment_confirmations(tmp_path):
    db = tmp_path / "campus.sqlite3"
    with Server(
        ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"), tmp_path, extra_args=["--database", str(db)]
    ) as server:
        seller, buyer, outsider = [
            await participant(server.port, db, name)
            for name in ("seller", "buyer", "visitor")
        ]
        try:
            ref = await async_upload_ref(db,seller)
            await seller.call(
                0x61,
                os.urandom(16)
                + b"\x01"
                + field("book", 64)
                + field("used", 256)
                + struct.pack("!IB", 4000,1)
                + ref + bytes(66),
            )
            await buyer.call(0x50, struct.pack("!II", 1, 3800))
            await buyer.call(0x51, struct.pack("!I", 1))
            await seller.call(0x51, struct.pack("!I", 1))
            await buyer.call(0x54, struct.pack("!I", 1))

            async def update(peer, action, version, note="", key=None):
                wire = (
                    struct.pack("!IIB", 1, version, action)
                    + (key or os.urandom(16))
                    + field(note, 256)
                )
                return await peer.call(0x67, wire)

            with pytest.raises(MarketError):
                await outsider.call(0x66, struct.pack("!I", 1))
            key = os.urandom(16)
            opened = await update(buyer, 1, 0, "描述与实物不符", key)
            assert opened == await update(buyer, 1, 0, "描述与实物不符", key)
            assert opened[0] == 1
            with pytest.raises(MarketError):
                await update(buyer, 1, 0, "changed", key)
            assert (await update(seller, 2, 1, "退还 38 元"))[0] == 2
            with pytest.raises(MarketError):
                await update(seller, 3, 2)
            assert (await update(buyer, 3, 2))[0] == 3
            first = await update(seller, 4, 3)
            assert first[0:2] == bytes([3, 1])
            last = await update(buyer, 4, 4)
            assert last[0:2] == bytes([4, 3])
            assert await buyer.call(0x66, struct.pack("!I", 1)) == last
        finally:
            for peer in (seller, buyer, outsider):
                await peer.close()
