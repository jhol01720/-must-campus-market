"""Publication and attachment checks on native campus clients."""

from contextlib import closing
import sqlite3
import struct
from uuid import uuid4

import pytest
from transaction_support import text_field
from test_move_batch import batch_payload, item_body
from test_move_deals import launch, NOW, clock
from test_wanted_native import POST, ticket_peer


@pytest.mark.parametrize("kind", [0x31, 0x61, 0x78, 0x73, 0x84])
def test_unverified_registration_cannot_bind_fresh_media(tmp_path, monkeypatch, kind):
    clock(tmp_path, monkeypatch)
    with (
        launch(tmp_path) as server,
        closing(sqlite3.connect(tmp_path / "campus.db")) as db,
    ):
        seller, buyer = [ticket_peer(server, db, n) for n in ("seller", "buyer")]
        ref = text_field(uuid4().hex, 33)
        seller.call(0x30, ref)
        title = "disk"
        if kind == 0x84:
            legacy = struct.pack("!64s256sI", b"disk", b"used", 900)
            iid = struct.unpack_from("!I", seller.call(0x10, legacy))[0]
            oid = struct.unpack_from("!I", buyer.call(0x55, struct.pack("!I", iid)))[0]
            seller.call(kind, struct.pack("!I", oid) + uuid4().bytes + ref, 2004)
            assert db.execute("SELECT count(*) FROM message").fetchone() == (0,)
            return
        if kind == 0x73:
            rule = struct.unpack_from(
                "!I", buyer.call(0x40, text_field("disk", 64) + bytes(4))
            )[0]
            wanted = struct.unpack_from(
                "!I",
                buyer.call(
                    0x70, uuid4().bytes + POST.pack(rule, b"disk", b"", 0, b"", 0)
                ),
            )[0]

        def request(row):
            if kind == 0x31:
                return row
            if kind == 0x61:
                return uuid4().bytes + b"\x02" + row
            if kind == 0x73:
                return uuid4().bytes + struct.pack("!IIB", wanted, 0, 2) + row
            return batch_payload(
                uuid4().bytes, 2, NOW + 100, [(NOW, NOW + 99)], [(2, row)]
            )

        seller.call(kind, request(item_body(title)), 1001)
        seller.call(kind, request(item_body(title, ref=ref)), 2004)
        assert db.execute("SELECT count(*) FROM catalog").fetchone() == (0,)


def test_original_zero_media_receipt_remains_replayable(tmp_path, monkeypatch):
    clock(tmp_path, monkeypatch)
    with (
        launch(tmp_path) as server,
        closing(sqlite3.connect(tmp_path / "campus.db")) as db,
    ):
        seller = ticket_peer(server, db, "seller")
        row = item_body("old")
        saved = seller.call(0x10, row[:324])
        key = uuid4().bytes
        data = b"\x02" + row
        with db:
            db.execute(
                "INSERT INTO receipt(owner,nonce,payload,result) VALUES(?,?,?,?)",
                (seller.user_id, key, data, saved),
            )
        assert seller.call(0x61, key + data) == saved
        seller.call(0x61, key + b"\x01" + row, 2005)
        assert db.execute("SELECT count(*) FROM catalog").fetchone() == (1,)


def test_batch_and_wanted_receipts_precede_fresh_validation(tmp_path, monkeypatch):
    from native_upload import upload_ref
    from test_move_batch import return_peer

    clock(tmp_path, monkeypatch)
    database = tmp_path / "campus.db"
    with launch(tmp_path) as server, closing(sqlite3.connect(database)) as db:
        seller, buyer = [ticket_peer(server, db, n) for n in ("seller", "buyer")]
        rule = struct.unpack_from(
            "!I", buyer.call(0x40, text_field("disk", 64) + bytes(4))
        )[0]
        wanted = struct.unpack_from(
            "!I",
            buyer.call(0x70, uuid4().bytes + POST.pack(rule, b"disk", b"", 0, b"", 0)),
        )[0]
        first = upload_ref(db, seller)
        second = upload_ref(db, seller)
        batch = batch_payload(
            uuid4().bytes,
            2,
            NOW + 300,
            [(NOW, NOW + 200)],
            [(2, item_body("disk", ref=first))],
        )
        response = (
            uuid4().bytes
            + struct.pack("!IIB", wanted, 0, 2)
            + item_body("disk", ref=second)
        )
        receipts = [seller.call(0x78, batch), seller.call(0x73, response)]
        # Rows from pre-attestation installations have their business receipts and
        # registered media_asset rows, but no media_verified records.
        with db:
            db.execute("DELETE FROM media_verified")
    with launch(tmp_path) as server, closing(sqlite3.connect(database)) as db:
        seller = return_peer(server, db, "seller")
        assert seller.call(0x78, batch) == seller.call(0x7B, batch[:16]) == receipts[0]
        assert (
            seller.call(0x73, response)
            == seller.call(0x77, response[:16])
            == receipts[1]
        )
        assert db.execute("SELECT count(*) FROM catalog").fetchone() == (2,)
