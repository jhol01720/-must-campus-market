"""M02/M03 against independent authenticated MCM1 sockets and durable SQLite state."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import sqlite3
import struct
from threading import Barrier
import time
from uuid import uuid4

from native_upload import upload_ref
from transaction_support import Server, StatusMismatch, text_field
from test_wanted_native import POST, ticket_peer

ROOT = Path(__file__).resolve().parents[2]
DEADLINE = int(datetime.fromisoformat("2030-06-02T18:00+08:00").timestamp())
NOW = DEADLINE - 3600 + 40  # Native window endpoints can have nonzero seconds.
WINDOWS = [(NOW, NOW + 1200), (NOW + 1800, DEADLINE)]
U32 = struct.Struct("!I")
PRIVATE = struct.Struct("!4I")
HEAD = struct.Struct("!BIIIB")


def launch(directory):
    return Server(
        ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"),
        directory,
        extra_args=("--bind-host", "127.0.0.1", "--database", directory / "campus.db"),
    )


def clock(directory, monkeypatch):
    path = directory / "clock"
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(path))
    path.write_text(str(NOW))
    return path


def publish(seller, db, titles):
    from test_move_batch import batch_payload, item_body

    items = []
    for name in titles:
        ref = upload_ref(db,seller)
        items.append((2, item_body(name, price=1200, ref=ref)))
    reply = seller.call(0x78, batch_payload(uuid4().bytes, 2, DEADLINE, WINDOWS, items))
    _, batch, _, _, count = HEAD.unpack_from(reply)
    assert count == len(items)
    return batch, list(struct.unpack_from("!" + "I" * count, reply, HEAD.size))


def negotiate(seller, buyer, item, batch):
    offer = U32.unpack_from(buyer.call(0x55, U32.pack(item)))[0]
    buyer.call(0x56, struct.pack("!III", offer, 0, 1000))
    pickup = uuid4().bytes + struct.pack("!5I", offer, batch, 1, NOW, DEADLINE)
    buyer.call(0x7D, pickup)
    assert PRIVATE.unpack(seller.call(0x80, U32.pack(offer))) == (
        batch,
        NOW,
        DEADLINE,
        2,
    )
    set_agree(seller, offer, batch, 2)
    return offer


def consent(offer, batch, version, listed=0):
    return uuid4().bytes + struct.pack("!IIIB", offer, batch, version, listed)


def set_agree(peer, offer, batch, version):
    return HEAD.unpack_from(peer.call(0x7C, consent(offer, batch, version)))[3]


def race(*actions):
    gate = Barrier(len(actions))

    def contender(fn):
        gate.wait(timeout=3)
        try:
            return 0, fn()
        except StatusMismatch as error:
            return error.actual, None

    with ThreadPoolExecutor(len(actions)) as workers:
        return list(workers.map(contender, actions))


def orders(db, item):
    return db.execute(
        "SELECT count(*) FROM order_terms o JOIN conversation c ON c.id=o.thread "
        "WHERE c.item=?",
        (item,),
    ).fetchone()[0]


def local_time(timestamp):
    return (
        datetime.fromtimestamp(timestamp, timezone(timedelta(hours=8)))
        .strftime("%Y-%m-%dT%H:%M")
        .encode()
    )


def meeting(tid, version, timestamp):
    return struct.pack(
        "!IIBB256s16s", tid, version, 1, 1, b"Library, Macau", local_time(timestamp)
    )


def test_m02_competing_reservations_and_stock(tmp_path, monkeypatch):
    clock(tmp_path, monkeypatch)
    with (
        launch(tmp_path) as srv,
        closing(sqlite3.connect(tmp_path / "campus.db")) as db,
    ):
        seller, a, b = [ticket_peer(srv, db, n) for n in ("seller", "alice", "bob")]
        batch, (lamp, chair, shelf, rival) = publish(
            seller, db, ["lamp", "chair", "shelf", "rival"]
        )
        offers = [negotiate(seller, buyer, lamp, batch) for buyer in (a, b)]
        peers = [a, b]
        keys = [consent(offer, batch, 2) for offer in offers]
        result = race(*[lambda i=i: peers[i].call(0x7C, keys[i]) for i in range(2)])
        assert sorted(status for status, _ in result) == [0, 2003]
        assert orders(db, lamp) == 1
        assert db.execute(
            "SELECT count(*) FROM move_order m JOIN conversation c ON c.id=m.offer "
            "JOIN catalog i ON i.id=c.item WHERE i.id=? AND i.state=2",
            (lamp,),
        ).fetchone() == (1,)
        winner = next(i for i, (status, _) in enumerate(result) if not status)
        reply = result[winner][1]
        assert peers[winner].call(0x7B, keys[winner][:16]) == reply
        assert peers[winner].call(0x7C, keys[winner]) == reply
        # A double-click sent with a separately generated nonce returns the same order.
        fresh = uuid4().bytes + keys[winner][16:]
        assert peers[winner].call(0x7C, fresh) == reply
        assert peers[winner].call(0x7B, fresh[:16]) == reply
        assert orders(db, lamp) == 1
        peers[winner].call(0x7C, keys[winner][:-1] + bytes([1]), 2005)
        peers[1 - winner].call(0x7B, keys[winner][:16], 2001)
        tid = HEAD.unpack_from(reply)[3]
        assert PRIVATE.unpack_from(peers[winner].call(0x80, U32.pack(offers[winner])))[
            :3
        ] == (batch, NOW, DEADLINE)
        peers[1 - winner].call(0x80, U32.pack(offers[winner]), 2001)
        peers[1 - winner].call(0x81, U32.pack(tid), 2001)
        frozen = struct.pack("!IBIIII", batch, 2, NOW, NOW + 1200, NOW + 1800, DEADLINE)
        assert peers[winner].call(0x81, U32.pack(tid)) == frozen
        seller.call(0x6B, meeting(tid, 0, NOW + 1400), 2002)
        seller.call(0x6B, meeting(tid, 0, NOW + 600))
        seller.call(0x6B, meeting(tid, 1, NOW + 1600), 2002)
        loser = peers[1 - winner]
        assert set_agree(loser, negotiate(seller, loser, chair, batch), batch, 2)
        seller.call(0x48, U32.pack(shelf))
        assert orders(db, shelf) == 0
        o = negotiate(seller, a, rival, batch)
        result = race(
            lambda: a.call(0x7C, consent(o, batch, 2)),
            lambda: seller.call(0x48, U32.pack(rival)),
        )
        assert sorted(st for st, _ in result) in ([0, 2002], [0, 2003])
        assert orders(db, rival) == (result[0][0] == 0)


def test_m03_deadline_old_entry_points_and_handoff(tmp_path, monkeypatch):
    path = clock(tmp_path, monkeypatch)
    with (
        launch(tmp_path) as srv,
        closing(sqlite3.connect(tmp_path / "campus.db")) as db,
    ):
        seller, a, b = [ticket_peer(srv, db, n) for n in ("seller", "alice", "bob")]
        batch, items = publish(
            seller, db, ["completed", "cancelled", "boundary", "expired", "wanted"]
        )
        first, cancelled, boundary, expired, wanted = items
        offers = [negotiate(seller, a, i, batch) for i in items[:4]]
        rule = U32.unpack_from(b.call(0x40, text_field("wanted", 64) + bytes(4)))[0]
        post = U32.unpack_from(
            b.call(0x70, uuid4().bytes + POST.pack(rule, b"wanted", b"", 0, b"", 0))
        )[0]

        def response(item):
            return uuid4().bytes + struct.pack("!II", post, item)

        resp = seller.call(0x73, response(wanted))
        rid = U32.unpack_from(resp, 4)[0]
        open_history = seller.call(0x73, response(expired))
        response_id = U32.unpack_from(open_history, 4)[0]
        open_wire = struct.pack("!II", post, response_id)
        original = b.call(0x75, uuid4().bytes + open_wire)
        # An overlap can expire while the batch itself still accepts new reservations.
        short = U32.unpack_from(a.call(0x55, U32.pack(wanted)))[0]
        a.call(0x56, struct.pack("!III", short, 0, 850))
        a.call(
            0x7D,
            uuid4().bytes + struct.pack("!5I", short, batch, 1, NOW + 1250, NOW + 1280),
            2002,
        )
        short_window = struct.pack("!5I", short, batch, 1, DEADLINE - 60, DEADLINE - 10)
        seller.call(0x7D, uuid4().bytes + short_window, 2004)
        a.call(0x7D, uuid4().bytes + short_window)
        assert set_agree(seller, short, batch, 2) == 0
        a.call(0x57, struct.pack("!II", short, 2), 2002)
        b.call(0x7C, consent(short, batch, 2), 2001)
        path.write_text(str(DEADLINE - 1))
        a.call(0x7C, consent(short, batch, 2), 2002)
        keys = [consent(o, batch, 2) for o in offers]
        receipts = [a.call(0x7C, key) for key in keys[:2]]
        tids = [HEAD.unpack_from(reply)[3] for reply in receipts]
        # A booking made in the last second can use the current Macau meeting minute.
        a.call(0x6B, meeting(tids[0], 0, DEADLINE - 120), 2002)
        a.call(0x6B, meeting(tids[0], 0, DEADLINE - 60))
        a.call(0x6B, meeting(tids[0], 1, DEADLINE), 2002)
        assert a.call(0x81, U32.pack(tids[0])) == struct.pack(
            "!IBII", batch, 1, DEADLINE - 60, DEADLINE
        )
        path.write_text(str(DEADLINE))
        a.call(0x7C, keys[2], 2002)
        path.write_text(str(DEADLINE + 1))
        a.call(0x7C, keys[3], 2002)
        assert [orders(db, i) for i in items] == [1, 1, 0, 0, 0]
        for op, body in (
            (0x51, U32.pack(offers[2])),
            (0x57, struct.pack("!II", offers[2], 2)),
            (0x5D, struct.pack("!II", offers[2], 2)),
            (0x21, U32.pack(offers[2])),
        ):
            seller.call(op, body, 2002)
        seller.call(0x73, response(boundary), 2002)
        b.call(0x75, uuid4().bytes + struct.pack("!II", post, rid), 2002)
        assert b.call(0x75, uuid4().bytes + open_wire) == original
        b.call(0x55, U32.pack(boundary), 2002)
        for kind in (0x20, 0x50):
            b.call(kind, struct.pack("!II", boundary, 500), 2002)
        a.call(
            0x53, U32.pack(offers[2]) + uuid4().bytes + text_field("Any new time?", 256)
        )
        a.call(0x54, U32.pack(tids[0]))
        case = a.call(
            0x67,
            struct.pack("!IIB", tids[0], 0, 1)
            + uuid4().bytes
            + text_field("Check lamp", 256),
        )
        assert case[0] == 1
        a.call(0x58, U32.pack(tids[1]))
        seller.call(0x59, U32.pack(tids[1]), 2002)
        a.call(0x7C, consent(offers[1], batch, 2), 2002)
        assert [
            db.execute("SELECT state FROM catalog WHERE id=?", (i,)).fetchone()[0]
            for i in items
        ] == [3, 4, 1, 1, 1]
        assert [a.call(0x7C, key) for key in keys[:2]] == receipts


def test_m02_lost_reply_receipt_failure_and_zero_price_restart(tmp_path, monkeypatch):
    """Deliver the final command over TCP, disconnect with its reply still unread."""
    from test_move_batch import batch_payload, item_body, return_peer

    clock(tmp_path, monkeypatch)
    path = tmp_path / "campus.db"
    with launch(tmp_path) as srv, closing(sqlite3.connect(path)) as db:
        seller, a = [ticket_peer(srv, db, n) for n in ("seller", "alice")]
        # Both seller windows intersect with the same buyer start. Their union
        # is a single interval, even though the seller entered two separate rows.
        reply = seller.call(
            0x78,
            batch_payload(
                uuid4().bytes,
                2,
                DEADLINE,
                [(NOW, NOW + 1200), (NOW + 300, DEADLINE)],
                [(2, item_body(name, ref=upload_ref(db,seller))) for name in ("lamp","open chat")],
            ),
        )
        _, batch, _, _, _, item, open_item = struct.unpack("!BIIIBII", reply)
        oid = U32.unpack_from(a.call(0x55, U32.pack(item)))[0]
        unopened = U32.unpack_from(a.call(0x55, U32.pack(open_item)))[0]
        unpriced_pickup = struct.pack("!5I", unopened, batch, 0, NOW, DEADLINE)
        a.call(0x7D, uuid4().bytes + unpriced_pickup)
        # Fixed-price consent is the seller's first price proposal. A new buyer
        # range invalidates that version, an identical range preserves it.
        assert HEAD.unpack_from(seller.call(0x7C, consent(oid, batch, 0, 1)))[3] == 0
        first_pickup = uuid4().bytes + struct.pack(
            "!5I", oid, batch, 1, NOW + 600, DEADLINE
        )
        a.call(0x7D, first_pickup)
        assert a.call(0x5A, struct.pack("!II", oid, 0))[20] == 4
        assert set_agree(seller, oid, batch, 2) == 0
        a.call(
            0x7D, uuid4().bytes + struct.pack("!5I", oid, batch, 2, NOW + 600, DEADLINE)
        )
        assert a.call(0x5A, struct.pack("!II", oid, 0))[20] == 5
        final = consent(oid, batch, 2)
        db.execute(
            "CREATE TRIGGER stop_final BEFORE INSERT ON move_receipt "
            "BEGIN SELECT RAISE(ABORT,'test receipt failure'); END"
        )
        a.call(0x7C, final, 9999)
        assert orders(db, item) == 0
        a.call(0x7B, final[:16], 2001)
        assert a.call(0x5A, struct.pack("!II", oid, 0))[20] == 5
        db.execute("DROP TRIGGER stop_final")
        a.rid += 1
        a.sock.sendall(
            struct.pack("!4sBBHII", b"MCM1", 1, 0x7C, 0, a.rid, len(final)) + final
        )
        deadline = time.monotonic() + 2
        while not orders(db, item) and time.monotonic() < deadline:
            time.sleep(0.005)
        assert orders(db, item) == 1
        a.close()
    with launch(tmp_path) as srv, closing(sqlite3.connect(path)) as db:
        a = return_peer(srv, db, "alice")
        receipt = a.call(0x7B, final[:16])
        tid = HEAD.unpack_from(receipt)[3]
        assert tid and receipt == a.call(0x7C, final)
        assert orders(db, item) == 1
        assert a.call(0x81, U32.pack(tid)) == struct.pack(
            "!IBII", batch, 1, NOW + 600, DEADLINE
        )
        assert PRIVATE.unpack(a.call(0x80, U32.pack(unopened))) == (
            batch,
            NOW,
            DEADLINE,
            1,
        )


def test_m03_renewal_requires_new_terms_and_preserves_old_orders(tmp_path, monkeypatch):
    from test_move_batch import renew_payload

    path = clock(tmp_path, monkeypatch)
    with (
        launch(tmp_path) as srv,
        closing(sqlite3.connect(tmp_path / "campus.db")) as db,
    ):
        seller, a = [ticket_peer(srv, db, n) for n in ("seller", "alice")]
        batch, (item, stock) = publish(seller, db, ["cancelled then relisted", "waiting"])
        o1 = negotiate(seller, a, item, batch)
        tid = set_agree(a, o1, batch, 2)
        assert tid
        a.call(0x58, U32.pack(tid))
        seller.call(0x59, U32.pack(tid))
        o2 = negotiate(seller, a, stock, batch)
        path.write_text(str(DEADLINE))
        renewed = seller.call(
            0x79,
            renew_payload(
                uuid4().bytes,
                batch,
                DEADLINE + 600,
                [(DEADLINE, DEADLINE + 600)],
                [item, stock],
            ),
        )
        new = HEAD.unpack_from(renewed)[1]
        assert new != batch
        # A historical order and its own original chat retain their old batch.
        assert PRIVATE.unpack(a.call(0x80, U32.pack(o1))) == (batch, NOW, DEADLINE, 2)
        assert U32.unpack_from(a.call(0x81, U32.pack(tid)))[0] == batch
        assert PRIVATE.unpack(a.call(0x80, U32.pack(o2))) == (new, 0, 0, 3)
        assert a.call(0x5A, struct.pack("!II", o2, 0))[20] == 4
        a.call(0x7C, consent(o2, batch, 2), 2005)
        a.call(0x7C, consent(o2, new, 2), 2005)
        assert set_agree(seller, o2, new, 3) == 0
        a.call(0x7C, consent(o2, new, 3), 2002)
        assert orders(db, stock) == 0
        a.call(
            0x7D,
            uuid4().bytes + struct.pack("!5I", o2, new, 3, DEADLINE, DEADLINE + 600),
        )
        assert set_agree(a, o2, new, 4) == 0
        assert set_agree(seller, o2, new, 4)
