"""Exercise rental agreements over authenticated MCM1 sockets."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from native_upload import upload_ref
from transaction_support import Server
from test_wanted_native import ticket_peer


def test_rental_short_loan(tmp_path):
    path = tmp_path / "campus.db"
    root = Path(__file__).resolve().parents[2]
    with (
        Server(root / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"), tmp_path,
               extra_args=("--bind-host", "127.0.0.1", "--database", path)) as server,
        closing(sqlite3.connect(path)) as db,
    ):
        owner = ticket_peer(server, db, "owner")
        borrower = ticket_peer(server, db, "borrower")

        def write(peer, action, **data):
            return json.loads(peer.call(0xB1, json.dumps(dict(
                action=action, nonce=uuid4().hex, **data)).encode()))

        item = write(owner, "publish", title="翻页笔", description="两小时", area="macau_campus",
                     photo=upload_ref(db, owner).rstrip(b"\x00").decode(),
                     rate_kind="free", deposit_kind="none")
        start = int(time.time()) + 86400
        order = write(borrower, "request", item=item["id"], start=start, end=start+7200)
        assert order["rent"] == order["deposit"] == 0
        write(owner, "confirm", id=order["id"], version=order["version"])
        state = write(borrower, "confirm", id=order["id"], version=order["version"])
        assert state["state"] == "reserved"


def test_rental_conflicting_confirmation(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from transaction_support import StatusMismatch

    path = tmp_path / "campus.db"
    root = Path(__file__).resolve().parents[2]
    with (
        Server(root / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"), tmp_path,
               extra_args=("--bind-host", "127.0.0.1", "--database", path)) as server,
        closing(sqlite3.connect(path)) as db,
    ):
        owner, first, second = [ticket_peer(server, db, name) for name in ("owner", "first", "second")]

        def write(peer, action, **data):
            return json.loads(peer.call(0xB1, json.dumps(dict(
                action=action, nonce=uuid4().hex, **data)).encode()))

        photo = upload_ref(db, owner).rstrip(b"\x00").decode()
        item = write(owner, "publish", title="录音笔", description="借两周", area="zhuhai",
                     photo=photo, rate_kind="week", rate=2000, deposit_kind="fixed", deposit=10000)
        start = int(time.time()) + 86400
        end = start + 14 * 86400
        orders = []
        for borrower in (first, second):
            order = write(borrower, "request", item=item["id"], start=start, end=end)
            order = write(owner, "revise", id=order["id"], version=1, start=start, end=end,
                          rent=4000, deposit=10000, conditions="配件齐全")
            write(owner, "confirm", id=order["id"], version=2)
            orders.append((borrower, order["id"]))
        barrier = Barrier(2)

        def finish(entry):
            peer, ident = entry
            barrier.wait(timeout=5)
            try:
                return write(peer, "confirm", id=ident, version=2)["state"]
            except StatusMismatch as error:
                assert "actual=2005" in str(error)
                return "conflict"

        with ThreadPoolExecutor(2) as pool:
            assert sorted(pool.map(finish, orders)) == ["conflict", "reserved"]
        assert db.execute("SELECT count(*) FROM rental_order WHERE active IS NOT NULL").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM rental_terms WHERE borrower_ok=1").fetchone() == (1,)
        adjacent = write(first, "request", item=item["id"], start=end, end=end+7200)
        write(first, "revise", id=adjacent["id"], version=1, start=end, end=end+7200, rent=300, deposit=0)
        write(first, "confirm", id=adjacent["id"], version=2)
        assert write(owner, "confirm", id=adjacent["id"], version=2)["state"] == "reserved"
        print(json.dumps({"competition":2,"reserved":1,"conflict":1,"adjacent":"reserved"}))
