"""Exercise wanted commands on authenticated MCM1 sockets with no HTTP translation."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import os
from pathlib import Path
import socket
import sqlite3
import struct
from uuid import uuid4
import zlib

import pytest

from native_upload import upload_ref
from transaction_support import Server, text_field

ROOT = Path(__file__).resolve().parents[2]
U32 = struct.Struct("!I")
POST = struct.Struct("!I64s64sB10sI")
CARD = struct.Struct("!IBB64s64sB10sI")
RESULT = struct.Struct("!4I")
RESPONSE = struct.Struct("!4I64s")


def ticket_peer(server, db, name):
    # The gateway issues these one-use tickets after OTP verification.
    password = uuid4().hex[:24]
    db.execute(
        "INSERT INTO ticket VALUES(?,?,?,?,unixepoch()+60)",
        (
            sha256(password.encode()).digest(),
            name + "@student.must.edu.mo",
            name,
            "register",
        ),
    )
    db.commit()
    peer = server.peer()
    _, peer.user_id = struct.unpack(
        "!II", peer.call(1, text_field(name, 16) + text_field(password, 32))
    )
    return peer


@pytest.fixture
def announcements():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.settimeout(0.2)
        yield listener


def test_wanted_rollback_privacy_and_native_replay(tmp_path, announcements):
    path = tmp_path / "campus.db"
    with (
        Server(
            ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"),
            tmp_path,
            udp_port=announcements.getsockname()[1],
            extra_args=("--bind-host", "127.0.0.1", "--database", path),
        ) as server,
        closing(sqlite3.connect(path)) as db,
    ):
        buyer, seller, other = [
            ticket_peer(server, db, name) for name in ("buyer", "seller", "other")
        ]
        rule = U32.unpack_from(
            buyer.call(0x40, text_field("book", 64) + U32.pack(5000))
        )[0]
        today = datetime.now(timezone(timedelta(hours=8))).date().isoformat().encode()
        key = uuid4().bytes
        payload = key + POST.pack(rule, b"book", b"", 3, today, 0)
        post, zero1, zero2, zero3 = RESULT.unpack(buyer.call(0x70, payload))
        assert post and (zero1, zero2, zero3) == (0, 0, 0)
        server.peer().call(0x71, bytes(6), 1002)
        seller.call(0x70, payload, 2004)
        seller.call(0x77, key, 2001)
        buyer.call(0x70, payload[:-1] + b"\x01", 2005)
        for wire in (
            POST.pack(rule, b"bad\0x", b"", 1, today, 0),
            POST.pack(rule, b"book", b"\xfe", 0, today, 0),
            POST.pack(rule, b"book", b"", 4, today, 0),
            POST.pack(rule, b"book", b"", 1, b"2099-02-29", 0),
            POST.pack(rule, b"book", b"", 1, b"2000-01-01", 0),
        ):
            buyer.call(0x70, uuid4().bytes + wire, 1001)
        public = CARD.unpack(seller.call(0x72, U32.pack(post)))
        assert (public[0], public[1], public[2], public[-2], public[-1]) == (
            post,
            0,
            0,
            today,
            0,
        )

        ref = upload_ref(db,seller)
        respond = (
            uuid4().bytes
            + struct.pack("!IIB", post, 0, 3)
            + struct.pack("!64s256sIB33s66x", b"book", b"photo", 4000, 1, ref)
        )
        for description in (b"", b"   ", "\u3000".encode()):
            invalid = (
                uuid4().bytes
                + respond[16:89]
                + description.ljust(256, b"\0")
                + respond[345:]
            )
            seller.call(0x73, invalid, 1001)
        other.call(0x73, respond, 2004)
        fail_insert = """CREATE TRIGGER stop_write BEFORE INSERT ON wanted_receipt
                         BEGIN SELECT RAISE(ABORT,'injected failure'); END"""
        db.execute(fail_insert)
        seller.call(0x73, respond, 9999)
        assert db.execute("SELECT count(*) FROM catalog").fetchone() == (0,)
        assert U32.unpack_from(seller.call(0x32, ref), 4)[0] == 0
        assert buyer.call(0x68, b"") == bytes(4)
        with pytest.raises(socket.timeout):
            announcements.recv(101)
        db.execute("DROP TRIGGER stop_write")
        saved = seller.call(0x73, respond)
        _, response, item, unopened = RESULT.unpack(saved)
        assert (
            response and item and not unopened and saved == seller.call(0x73, respond)
        )
        event = announcements.recv(101)
        magic, version, kind, size, eid, iid, trade, sid, uid, amount, title, crc = (
            struct.unpack("!4sBBH6I64sI", event)
        )
        assert (magic, version, kind, size, eid, iid, trade, sid, uid, amount) == (
            b"MCU3",
            1,
            1,
            100,
            1,
            item,
            0,
            seller.user_id,
            0,
            4000,
        )
        assert title == text_field("book", 64) and crc == zlib.crc32(event[:-4])
        with pytest.raises(socket.timeout):
            announcements.recv(101)
        assert U32.unpack(buyer.call(0x68, b"")) == (1,)
        assert db.execute(
            "SELECT city FROM catalog WHERE id=?", (item,)
        ).fetchone() == (3,)
        assert other.call(0x74, struct.pack("!II", post, 0)) == bytes(4)
        select = uuid4().bytes + struct.pack("!II", post, response)
        other.call(0x75, select, 2004)
        db.execute(fail_insert)
        buyer.call(0x75, select, 9999)
        assert db.execute("SELECT count(*) FROM conversation").fetchone() == (0,)
        assert U32.unpack_from(buyer.call(0x65, U32.pack(item)), 437) == (0,)
        db.execute("DROP TRIGGER stop_write")
        existing = U32.unpack_from(buyer.call(0x55, U32.pack(item)))[0]
        opened = RESULT.unpack(buyer.call(0x75, select))
        assert opened == (post, response, item, existing)
        close = uuid4().bytes + U32.pack(post) + b"\x01"
        seller.call(0x76, close, 2004)
        assert RESULT.unpack(buyer.call(0x76, close)) == (post, 0, 0, 0)
        seller.call(0x73, uuid4().bytes + struct.pack("!II", post, item), 2002)
        assert RESULT.unpack(buyer.call(0x75, uuid4().bytes + select[16:])) == opened
        assert seller.call(0x77, respond[:16]) == saved
        assert buyer.call(0x71, bytes(6)) == bytes(4)
        assert CARD.unpack(buyer.call(0x71, bytes(5) + b"\x01")[4:])[1:3] == (1, 1)


def test_wanted_cursor_and_close_race(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from transaction_support import StatusMismatch

    path = tmp_path / "campus.db"
    with (
        Server(
            ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"),
            tmp_path,
            extra_args=("--bind-host", "127.0.0.1", "--database", path),
        ) as server,
        closing(sqlite3.connect(path)) as db,
    ):
        buyer, seller = [ticket_peer(server, db, name) for name in ("buyer", "seller")]
        rule = U32.unpack_from(buyer.call(0x40, text_field("book", 64) + bytes(4)))[0]
        payload = POST.pack(rule, b"book", b"", 1, b"", 0)
        post_ids = [
            RESULT.unpack(buyer.call(0x70, uuid4().bytes + payload))[0]
            for _ in range(22)
        ]
        post = post_ids[-1]
        responses = []
        for i in range(21):
            item = seller.post(title=f"book {i}").item_id
            saved = RESULT.unpack(
                seller.call(0x73, uuid4().bytes + struct.pack("!II", post, item))
            )
            responses.append(saved[1])
        for kind, ids, record in [(0x71, post_ids, CARD), (0x74, responses, RESPONSE)]:
            seen = []
            before = 0
            while True:
                query = (
                    struct.pack("!IBB", before, 1, 0)
                    if kind == 0x71
                    else struct.pack("!II", post, before)
                )
                page = buyer.call(kind, query)
                rows = list(record.iter_unpack(page[4:]))
                seen.extend(row[0] for row in rows)
                before = U32.unpack_from(page)[0]
                if not before:
                    break
                assert before == rows[-1][0] and len(rows) == 20
            assert seen == ids[::-1]

        gate = Barrier(2)
        item = seller.post(title="race").item_id
        response_key = uuid4().bytes

        def close():
            gate.wait(timeout=3)
            return buyer.call(0x76, uuid4().bytes + U32.pack(post) + bytes([2]))

        def respond():
            gate.wait(timeout=3)
            try:
                return seller.call(0x73, response_key + struct.pack("!II", post, item))
            except StatusMismatch as exc:
                # The only legal failure is that close committed first.
                assert exc.actual == 2002
                return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            closing_post = pool.submit(close)
            responding = pool.submit(respond)
            closed = closing_post.result()
            response = responding.result()
        assert RESULT.unpack(closed) == (post, 0, 0, 0)
        if response:
            assert seller.call(0x77, response_key) == response
        else:
            seller.call(0x77, response_key, 2001)
        assert db.execute(
            "SELECT count(*) FROM wanted_response WHERE post=?", (post,)
        ).fetchone() == (21 + bool(response),)

        expired = post_ids[0]
        db.execute(
            "UPDATE wanted_post SET deadline='2000-01-01' WHERE id=?", (expired,)
        )
        db.commit()
        assert CARD.unpack(seller.call(0x72, U32.pack(expired)))[1] == 3
        seller.call(0x73, uuid4().bytes + struct.pack("!II", expired, item), 2002)
        seller.call(0x73, uuid4().bytes + struct.pack("!II", post, item), 2002)


def test_withdrawn_detail_only_for_owner_and_respondents(tmp_path):
    path = tmp_path / "campus.db"
    with (
        Server(
            ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"),
            tmp_path,
            extra_args=("--bind-host", "127.0.0.1", "--database", path),
        ) as server,
        closing(sqlite3.connect(path)) as db,
    ):
        buyer, seller, stranger = [
            ticket_peer(server, db, name) for name in ("buyer", "seller", "stranger")
        ]
        rule = U32.unpack_from(buyer.call(0x40, text_field("book", 64) + bytes(4)))[0]
        post = U32.unpack_from(
            buyer.call(0x70, uuid4().bytes + POST.pack(rule, b"book", b"", 1, b"", 0))
        )[0]
        iid = seller.post(title="book").item_id
        rid = RESULT.unpack(
            seller.call(0x73, uuid4().bytes + struct.pack("!II", post, iid))
        )[1]
        select = struct.pack("!II", post, rid)
        chat = buyer.call(0x75, uuid4().bytes + select)
        assert CARD.unpack(stranger.call(0x72, U32.pack(post)))[1:3] == (0, 0)
        buyer.call(0x76, uuid4().bytes + U32.pack(post) + bytes([2]))
        stranger.call(0x72, U32.pack(post), 2001)
        for reader, own in [(buyer, 1), (seller, 0)]:
            assert CARD.unpack(reader.call(0x72, U32.pack(post)))[1:3] == (2, own)
        stranger.call(0x73, uuid4().bytes + struct.pack("!II", post, iid), 2002)
        assert buyer.call(0x75, uuid4().bytes + select) == chat
