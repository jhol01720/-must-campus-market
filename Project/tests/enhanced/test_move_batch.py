"""Real MCM1/SQLite tests for move-out publication, filtering and renewal."""
from contextlib import closing
from hashlib import sha256
import os
import sqlite3
import struct
from uuid import uuid4

from native_upload import upload_ref
from transaction_support import Server, text_field
from test_wanted_native import ROOT, ticket_peer

U32 = struct.Struct("!I")
PAIR = struct.Struct("!II")


def item_body(title, *, price=1200, ref=None):
    return struct.pack("!64s256sIB33s66x", title.encode(), b"item description",
                       price, int(ref is not None), ref or b"")


def batch_payload(key, scene, deadline, windows, items):
    slots = b"".join(PAIR.pack(*window) for window in windows)
    rows = b"".join(struct.pack("!BH", city, len(body)) + body for city, body in items)
    return key + struct.pack("!BIB", scene, deadline, len(windows)) + slots + bytes([len(items)]) + rows


def renew_payload(key, previous, deadline, windows, ids):
    return (key + struct.pack("!IIB", previous, deadline, len(windows))
            + b"".join(PAIR.pack(*window) for window in windows)
            + bytes([len(ids)]) + b"".join(U32.pack(i) for i in ids))


def return_peer(server, db, name):
    secret = uuid4().hex[:24]
    db.execute("INSERT INTO ticket VALUES(?,?,?,?,unixepoch()+60)",
               (sha256(secret.encode()).digest(), name + "@student.must.edu.mo", name, "login"))
    db.commit()
    peer = server.peer()
    peer.call(1, text_field(name, 16) + text_field(secret, 32))
    return peer


def test_batch_rollback_scope_expiry_renew_restart(tmp_path, monkeypatch):
    now = 2_000_000_000
    clock = tmp_path / "now"
    clock.write_text(str(now))
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    path = tmp_path / "campus.db"
    args = ("--bind-host", "127.0.0.1", "--database", path)
    binary = ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server")
    windows = [(now, now + 200), (now + 400, now + 600)]
    ends = now + 600
    with Server(binary, tmp_path, extra_args=args) as server, closing(sqlite3.connect(path)) as db:
        seller, reader = [ticket_peer(server, db, who) for who in ("seller", "reader")]
        key = uuid4().bytes
        photo = upload_ref(db, seller)
        rows = [(2, item_body("lamp", ref=photo)), (3, item_body("book", ref=upload_ref(db,seller)))]
        bad = batch_payload(key, 2, ends, windows, [rows[0], (3, item_body("book", ref=photo))])
        failure = seller.call(0x78, bad, 2002)
        assert b"item 2: images" in failure
        assert db.execute("SELECT count(*) FROM catalog").fetchone() == (0,)
        assert U32.unpack_from(seller.call(0x32, photo), 4)[0] == 0
        request = batch_payload(key, 2, ends, windows, rows)
        db.execute("CREATE TRIGGER fault BEFORE INSERT ON move_receipt BEGIN SELECT RAISE(ABORT,'fault'); END")
        seller.call(0x78, request, 9999)
        assert db.execute("SELECT count(*) FROM move_batch").fetchone() == (0,)
        db.execute("DROP TRIGGER fault")
        result = seller.call(0x78, request)
        op, batch, offer, trade, count, lamp, book = struct.unpack("!BIIIBII", result)
        assert (op, offer, trade, count) == (0x78, 0, 0, 2)
        assert lamp != book and result == seller.call(0x78, request) == seller.call(0x7B, key)
        reader.call(0x7B, key, 2001)
        seller.call(0x78, bad, 2005)
        assert db.execute("SELECT city FROM catalog ORDER BY id").fetchall() == [(2,), (3,)]
        public = reader.call(0x7A, U32.pack(book))
        assert struct.unpack("!IBIIB4I", public) == (batch, 2, ends, now, 2, *windows[0], *windows[1])
        regular = seller.post(title="normal").item_id
        assert reader.call(0x7A, U32.pack(regular)) == bytes(4)
        def catalog(city, start=0, end=0):
            body = struct.pack("!IBBBB I 256x II", 0, city, 2, 1, 0, 0, start, end)
            return reader.call(0x62, body)
        for city, iid in [(2, lamp), (1, book), (3, book)]:
            page = catalog(city, now, now + 1)
            assert page[5:8] == b"\x01\x00\x01" and U32.unpack_from(page, 9)[0] == iid
        assert catalog(0, now + 200, now + 400)[5] == 0
        assert seller.call(0x7E, b"") == b""
        clock.write_text(str(ends))
        assert catalog(0, now, ends + 1000)[5] == 0
        assert catalog(2)[5] == 1
        assert seller.call(0x7E, b"") == U32.pack(batch) == seller.call(0x7E, b"")
        assert reader.call(0x7E, b"") == b""
        rkey = uuid4().bytes
        renewal = renew_payload(rkey, batch, ends+1000, [(ends+10, ends+900)], [book])
        reader.call(0x79, renewal, 2004)
        renewed = seller.call(0x79, renewal)
        new_batch = U32.unpack_from(renewed, 1)[0]
        assert new_batch != batch and renewed == seller.call(0x79, renewal)
        assert U32.unpack_from(reader.call(0x7A, U32.pack(lamp)))[0] == batch
    with Server(binary, tmp_path, extra_args=args) as restarted, closing(sqlite3.connect(path)) as db:
        seller = return_peer(restarted, db, "seller")
        assert seller.call(0x7B, rkey) == seller.call(0x79, renewal) == renewed
        assert U32.unpack_from(seller.call(0x7A, U32.pack(book)))[0] == new_batch
        assert seller.call(0x7E, b"") == U32.pack(batch)
        assert db.execute("SELECT count(*) FROM move_reminder").fetchone() == (1,)
        assert db.execute("SELECT batch,item FROM move_member ORDER BY batch,item").fetchall() == [
            (batch, lamp), (batch, book), (new_batch, book)]


def test_scenes_prices_window_validation_and_filtered_paging(tmp_path, monkeypatch):
    now = 2_000_000_000
    clock = tmp_path / "now"
    clock.write_text(str(now))
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    path = tmp_path / "campus.db"
    args = ("--bind-host", "127.0.0.1", "--database", path)
    binary = ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server")
    with Server(binary, tmp_path, extra_args=args) as server, closing(sqlite3.connect(path)) as db:
        seller = ticket_peer(server, db, "seller")
        fixed = item_body("fixed")
        fixed = fixed[:64] + bytes(256) + fixed[320:]  # Optional description matches ordinary 0x31.
        rows = [(0, fixed),
                (0, item_body("expected") + U32.pack(1200)),
                (0, item_body("range") + U32.pack(2500)),
                (0, item_body("open", price=0) + U32.pack(0))]
        for windows in [[], [(now, now)], [(now, now+101)], [(now-2, now-1)],
                        [(now+1, now+2)]*9, [(now+1, now+2)]*2]:
            seller.call(0x78, batch_payload(uuid4().bytes, 4, now+100, windows, rows), 1001)
        windows = [(now+10, now+60)]
        for scene in (0, 1, 5):
            seller.call(0x78, batch_payload(uuid4().bytes, scene, now+100, windows, rows), 1001)
        for key, invalid in [(bytes(16), rows), (uuid4().bytes, []), (uuid4().bytes, [rows[0]]*9)]:
            request = batch_payload(key, 3, now+100, windows, invalid)
            seller.call(0x78, request, 1001)
        assert db.execute("SELECT count(*) FROM move_batch").fetchone()[0] == 0
        eligible = []
        for scene in (2, 3, 4):
            fresh = [(area, data[:324] + bytes([1]) + upload_ref(db,seller) + bytes(66) + data[424:]) for area,data in rows]
            request = batch_payload(uuid4().bytes, scene, now+100, windows, fresh)
            receipt = seller.call(0x78, request)
            _, batch, _, _, count, *ids = struct.unpack("!BIIIB4I", receipt)
            assert count == 4 and len(set(ids)) == 4
            assert db.execute("SELECT DISTINCT c.city FROM catalog c JOIN move_current m ON m.item=c.id "
                              "WHERE m.batch=?", (batch,)).fetchall() == [(scene,)]
            eligible += ids
        for i in range(10):
            seller.post(title=f"ordinary {i}")
        collected = []
        before = 0
        while True:
            query = struct.pack("!IBBBB I 256x II", before, 0, 2, 3, 0, 0, now, now+30)
            page = seller.call(0x62, query)
            before, _, count, bitmap = struct.unpack_from("!IBBH", page)
            assert bitmap == (1 << count) - 1
            collected.extend(U32.unpack_from(page, 9 + 437*i)[0] for i in range(count))
            if not before:
                break
        assert collected == eligible[::-1]
        # A stale selection submitted as an item becomes unavailable skips that item.
        book, withdrawn = eligible[-4:-2]
        seller.call(0x48, U32.pack(withdrawn))
        renewal_key = uuid4().bytes
        request = renew_payload(renewal_key, batch, now+250, [(now+110, now+200)], [book, withdrawn])
        saved = seller.call(0x79, request)
        clock.write_text(str(now+100))
        assert saved == seller.call(0x79, request)
        assert struct.unpack_from("!BI", saved, 13) == (1, book)
        assert U32.unpack_from(seller.call(0x7A, U32.pack(withdrawn)))[0] == batch
