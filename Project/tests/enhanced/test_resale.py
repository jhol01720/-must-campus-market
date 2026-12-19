"""Resale owns one durable listing per completed sale order."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import sqlite3
import struct
from threading import Barrier
from uuid import uuid4

from native_upload import upload_ref
from test_move_batch import item_body, return_peer
from test_move_deals import launch
from test_wanted_native import ticket_peer

U32 = struct.Struct("!I")


def reserve(seller, buyer, iid):
    oid = U32.unpack_from(buyer.call(0x55, U32.pack(iid)))[0]
    seller.call(0x5D, struct.pack("!II", oid, 0))
    return U32.pack(U32.unpack_from(buyer.call(0x57, struct.pack("!II", oid, 1)))[0])


def publish(peer, db, name):
    media = upload_ref(db, peer)
    row = item_body(name, price=1200, ref=media)
    iid = U32.unpack_from(peer.call(0x61, bytes(16) + b"\x02" + row))[0]
    return iid, media


def resale_body(trade, area, title, media, price=1200):
    item = item_body(title, price=price, ref=media)
    condition = "【瑕疵声明：有已知瑕疵】机壳有擦痕。".encode().ljust(256, bytes(1))
    return trade + bytes((1, area, 2)) + item[:64] + condition + item[320:] + bytes((1, 0, 0))


def test_resale_contention_receipt_and_next_sale(tmp_path):
    path = tmp_path / "campus.db"
    with launch(tmp_path) as server, closing(sqlite3.connect(path)) as db:
        seller, buyer, third = [ticket_peer(server, db, name) for name in ("seller", "buyer", "third")]
        original, old_media = publish(seller, db, "Original screen")
        trade = reserve(seller, buyer, original)
        buyer.call(0xB4, trade, 2002)
        buyer.call(0x54, trade)
        frozen = buyer.call(0x64, trade)
        seller.call(0xB4, trade, 2004)
        third.call(0xB4, trade, 2004)
        assert buyer.call(0xB4, trade) == bytes(4)
        second = return_peer(server, db, "buyer")
        old_body = resale_body(trade, 1, "Old picture", old_media)
        buyer.call(0xB5, old_body, 2004)
        bodies = [
            resale_body(trade, 1, "Screen now", upload_ref(db, buyer), 850),
            resale_body(trade, 3, "Screen current", upload_ref(db, buyer), 900),
        ]
        buyer.call(0xB5, bodies[0][:4] + bytes(1) + bodies[0][5:], 1001)
        buyer.call(0xB5, bodies[0][:-3] + bytes((2, 0, 0)), 1001)
        buyer.call(0xB5, bodies[0][:71] + b"unspecified".ljust(256, bytes(1)) + bodies[0][327:], 1001)
        with db:
            db.execute("CREATE TRIGGER resale_fault BEFORE INSERT ON resale_source "
                       "BEGIN SELECT RAISE(ABORT,'test write failure'); END")
        buyer.call(0xB5, bodies[0], 9999)
        assert db.execute("SELECT count(*) FROM catalog").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM media_declaration").fetchone() == (0,)
        assert buyer.call(0xB4, trade) == bytes(4)
        with db:
            db.execute("DROP TRIGGER resale_fault")
        barrier = Barrier(2)

        def submit(entry):
            peer, body = entry
            barrier.wait(timeout=5)
            return peer.call(0xB5, body)

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(submit, zip((buyer, second), bodies)))
        assert results[0] == results[1]
        iid = U32.unpack(results[0])[0]
        assert iid != original
        assert db.execute("SELECT count(*) FROM catalog").fetchone() == (2,)
        assert db.execute("SELECT trade,item FROM resale_source").fetchall() == [(U32.unpack(trade)[0], iid)]
        assert db.execute(
            "SELECT d.declaration FROM media_declaration d JOIN media_asset m ON d.ref=m.ref WHERE m.item=?",
            (iid,),
        ).fetchall() == [("actual",)]
        # The edit endpoint must preserve the same disclosures as the initial resale.
        winning = next(body for body in bodies if buyer.call(0x65, U32.pack(iid))[0] == body[5])
        edit = U32.pack(iid) + bytes(4) + winning[5:]
        assert buyer.call(0x65, U32.pack(iid) + bytes((1, 1, 1)))[447] == 1
        buyer.call(0xB8, edit[:-3] + bytes((2, 0, 0)), 1001)
        buyer.call(0xB8, edit[:74] + b"plain".ljust(256, bytes(1)) + edit[330:], 1001)
        assert U32.unpack_from(buyer.call(0xB8, edit))[0] == iid
        buyer.call(0x48, U32.pack(iid))
        assert buyer.call(0xB7, trade) == U32.pack(iid)
        next_trade = reserve(buyer, third, iid)
        third.call(0x54, next_trade)
        assert buyer.call(0x64, trade) == frozen
        assert third.call(0xB4, next_trade) == bytes(4)
        third.call(0x64, trade, 2001)
        buyer.call(0xB7, trade, 2002)
    with launch(tmp_path) as server, closing(sqlite3.connect(path)) as db:
        buyer = return_peer(server, db, "buyer")
        # Retry the original publish command after restart and a later sale.
        assert buyer.call(0xB5, bodies[0]) == U32.pack(iid)
        assert buyer.call(0x64, trade) == frozen


def test_returned_and_cancelled_orders_cannot_resell(tmp_path):
    with launch(tmp_path) as server, closing(sqlite3.connect(tmp_path / "campus.db")) as db:
        seller, buyer = [ticket_peer(server, db, name) for name in ("seller", "buyer")]
        original, _ = publish(seller, db, "Returnable screen")
        cancelled = reserve(seller, buyer, original)
        buyer.call(0x58, cancelled)
        buyer.call(0xB4, cancelled, 2002)
        seller.call(0x59, cancelled)
        trade = reserve(seller, buyer, original)
        buyer.call(0x54, trade)
        seller.call(0xB6, trade, 2004)
        assert buyer.call(0xB6, trade) == b""
        buyer.call(0xB4, trade, 2002)
        body = resale_body(trade, 2, "Returned screen", upload_ref(db, buyer))
        buyer.call(0xB5, body, 2002)
        assert db.execute("SELECT count(*) FROM catalog").fetchone() == (1,)

def test_rental_order_does_not_supply_sale_provenance(tmp_path):
    with launch(tmp_path) as server, closing(sqlite3.connect(tmp_path / "campus.db")) as db:
        owner, borrower = [ticket_peer(server, db, name) for name in ("owner", "borrower")]

        def write(peer, action, **data):
            body = dict(action=action, nonce=uuid4().hex, **data)
            return json.loads(peer.call(0xB1, json.dumps(body).encode()))

        item = write(owner, "publish", title="Borrowable projector", description="Two hours",
                     area="macau_campus", rate_kind="free", deposit_kind="none",
                     photo=upload_ref(db, owner).rstrip(bytes(1)).decode())
        rental = write(borrower, "request", item=item["id"], start=2000000000, end=2000007200)
        write(owner, "confirm", id=rental["id"], version=1)
        assert write(borrower, "confirm", id=rental["id"], version=1)["state"] == "reserved"
        source = U32.pack(rental["id"])
        borrower.call(0xB4, source, 2001)
        borrower.call(0xB5, resale_body(source, 2, "Rental projector", upload_ref(db, borrower)), 2001)
        assert db.execute("SELECT count(*) FROM catalog").fetchone() == (0,)
