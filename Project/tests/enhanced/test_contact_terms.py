"""Participant protection, frozen promises and return routes on real MCM1 sockets."""

from contextlib import closing
import sqlite3
import struct
from uuid import uuid4

import pytest
from transaction_support import text_field
from native_upload import upload_ref
from test_move_deals import launch, clock, NOW
from test_wanted_native import ticket_peer

ID = struct.Struct("!I")
DRAFT = struct.Struct("!IIB256s256s")
FROZEN = struct.Struct("!BIBQ256s256s")


@pytest.fixture
def market(tmp_path, monkeypatch):
    path = clock(tmp_path, monkeypatch)
    with (
        launch(tmp_path) as srv,
        closing(sqlite3.connect(tmp_path / "campus.db")) as db,
    ):
        parties = [ticket_peer(srv, db, n) for n in ("seller", "alice", "bob")]
        yield (*parties, path, db)


def thread(s, a):
    item = ID.unpack_from(
        s.call(0x10, struct.pack("!64s256sI", b"disk", b"hard drive", 5000))
    )[0]
    return ID.unpack_from(a.call(0x55, ID.pack(item)))[0]


def message(oid, text="我到了"):
    return ID.pack(oid) + uuid4().bytes + text_field(text, 256)


def test_one_way_window_and_object_scoped_cooldown(market):
    s, a, b, path, _ = market
    first, second, other = thread(s, a), thread(s, a), thread(s, b)
    wire = message(first)
    reply = s.call(0x53, wire)
    for i in range(11):
        s.call(0x53, message(second if i % 2 else first))
    path.write_text(str(NOW + 12))
    s.call(0x53, message(second), 2008)
    assert s.call(0x53, wire) == reply
    s.call(0x53, message(other))
    path.write_text(str(NOW + 71))
    s.call(0x53, message(first), 2008)
    path.write_text(str(NOW + 72))
    for i in range(12):
        s.call(0x53, message(second))
    a.call(0x53, message(first, "收到"))
    s.call(0x53, message(second))


def test_contact_blocks_across_threads_and_retry_does_not_reapply(market):
    s, a, b, _, db = market
    one, two, other = thread(s, a), thread(s, a), thread(s, b)
    block = ID.pack(one) + uuid4().bytes + bytes([1])
    assert a.call(0xA1, block)[0] == 1
    s.call(0x53, message(two), 2007)
    a.call(0x53, message(one), 2007)
    s.call(0x53, message(other))
    a.call(0x56, struct.pack("!III", one, 0, 2000))
    s.call(0xA1, ID.pack(two) + uuid4().bytes + bytes([0]))
    s.call(0x53, message(two), 2007)
    a.call(0xA1, ID.pack(two) + uuid4().bytes + bytes([0]))
    a.call(0xA1, block)
    s.call(0x53, message(two))
    b.call(0xA0, ID.pack(one), 2001)


def test_rewrite_filter_is_only_for_ordinary_messages(market):
    s, a, _, _, _ = market
    oid = thread(s, a)
    for term in ["你是个废物", "你是個廢物"]:
        s.call(0x53, message(oid, term), 2009)
    s.call(0x53, message(oid, "别给陌生人转账"))
    assert (
        a.call(0x5A, struct.pack("!II", oid, 0))[32 + 8 :].rstrip(b"\0").decode()
        == "别给陌生人转账"
    )


def test_conversation_time_is_optional_and_private(market):
    seller, buyer, visitor, _, db = market
    oid = thread(seller, buyer)
    mid, = ID.unpack(seller.call(0x53, message(oid)))
    request = struct.pack("!II", oid, 0)
    legacy = buyer.call(0x5A, request)
    stamped = buyer.call(0x5A, request + b"\x01")
    assert stamped[:-4] == legacy
    assert ID.unpack(stamped[-4:]) == (NOW,)
    visitor.call(0x5A, request + b"\x01", 2004)
    db.execute("DELETE FROM message_clock WHERE message=?", (mid,))
    db.commit()
    assert buyer.call(0x5A, request + b"\x01") == legacy + bytes(4)


@pytest.mark.parametrize(
    ("enabled", "offset", "route"),
    [(1, 86399, 1), (1, 86400, 2), (1, 86401, 2), (0, 1, 2)],
)
def test_bilateral_version_freeze_and_return_boundary(market, enabled, offset, route):
    s, a, b, path, db = market
    oid = thread(s, a)
    a.call(0x56, struct.pack("!III", oid, 0, 4500))
    a.call(0x57, struct.pack("!II", oid, 1))
    edit = uuid4().bytes + DRAFT.pack(oid, 1, enabled, b"512 GB", b"dent")
    s.call(0xA3, edit)
    s.call(0xA3, edit)
    a.call(0x57, struct.pack("!II", oid, 1), 2005)
    s.call(0x57, struct.pack("!II", oid, 2))
    assert len(db.execute("SELECT id FROM order_terms").fetchall()) == 0
    a.call(0x57, struct.pack("!II", oid, 2))
    tid = db.execute("SELECT id FROM order_terms").fetchone()[0]
    s.call(0xA3, uuid4().bytes + DRAFT.pack(oid, 2, 0, b"256 GB", b""), 2002)
    b.call(0xA4, ID.pack(tid), 2001)
    a.call(0x54, ID.pack(tid))
    frozen, version, policy, at, spec, defects = FROZEN.unpack(
        a.call(0xA4, ID.pack(tid))
    )
    assert (frozen, version, policy, at, spec.rstrip(b"\0"), defects.rstrip(b"\0")) == (
        1,
        2,
        enabled,
        NOW,
        b"512 GB",
        b"dent",
    )
    path.write_text(str(NOW + offset))
    request = (
        struct.pack("!IIB", tid, 0, 6) + uuid4().bytes + text_field("申请退回", 256)
    )
    s.call(0x67, request, 2004)
    case = a.call(0x67, request)
    assert (case[0], case[2]) == (1, route)
    path.write_text(str(NOW + 86402))
    assert a.call(0x67, request) == case
    assert a.call(0x67, request[:9] + uuid4().bytes + request[25:]) == case


@pytest.mark.asyncio
async def test_original_conversation_promises_contact_controls_and_order_receipt(
    tmp_path,
):
    from test_campus_architecture import Campus, listing, post, success
    from test_web import upload

    campus = Campus(tmp_path)
    async with campus.run():
        seller = await campus.sign_in("seller")
        buyer = await campus.sign_in("buyer")
        ref = await upload(seller)
        item = success(await post(seller, "/items", {**listing(), "images": [ref]}))
        oid = success(await post(buyer, f"/items/{item['item_id']}/inquiry"))[
            "offer_id"
        ]
        base = f"/offers/{oid}"
        success(await post(buyer, base + "/contact", {"blocked": True}))
        assert success(await seller.get("/api" + base + "/contact"))["blocked_by_other"]
        assert (
            await post(seller, base + "/messages", {"text": "在门口"})
        ).status_code == 403
        success(await post(buyer, base + "/contact", {"blocked": False}))
        revised = success(
            await post(
                seller,
                base + "/promise",
                {
                    "version": 0,
                    "promised_specs": "512 GB",
                    "defects": "dent",
                    "return_24h": True,
                },
            )
        )
        assert revised["version"] == 1
        assert success(await buyer.get("/api" + base + "/promise")) == revised
        success(await post(buyer, base + "/agree-listed", {"version": 1}))
        offer = success(await post(seller, base + "/agree", {"version": 2}))
        trade = "/trades/" + str(offer["trade_id"])
        terms = success(await buyer.get("/api" + trade + "/terms"))
        assert (
            terms["agreement"]["promised_specs"],
            terms["agreement"]["version"],
        ) == ("512 GB", 2)
        success(await post(buyer, trade + "/complete"))
        returned = success(
            await post(
                buyer,
                trade + "/after-sale",
                {"action": "return", "version": 0, "note": "申请退货"},
            )
        )
        assert returned["return_route"] == "arrange_return"
        assert returned["return_request_id"] == offer["trade_id"]


def test_r03_recompute_current_stock_and_version_without_penalty(market):
    seller, buyer, outsider, _, db = market
    oid = thread(seller, buyer)
    buyer.call(0x5D, struct.pack("!II", oid, 0))
    agreement = seller.call(0x57, struct.pack("!II", oid, 1))
    tid = ID.unpack_from(agreement, 16)[0]
    data = ID.pack(oid)
    snapshot = seller.call(0xA5, data)
    assert struct.unpack("!BIII", snapshot) == (2, 1, tid, 1)
    assert seller.call(0xA5, data) == snapshot
    outsider.call(0xA5, data, 2001)
    item = ID.unpack_from(agreement, 4)[0]
    outsider.call(0x20, struct.pack("!II", item, 5000), 2003)
    buyer.call(0x58, ID.pack(tid))
    seller.call(0x59, ID.pack(tid))
    assert seller.call(0xA5, data)[0] == 1
    outsider.call(0x20, struct.pack("!II", item, 5000))


def test_mixed_attachment_cooldown_block_and_rejected_attachment_rollback(market):
    s, a, _, _, db = market
    one, two = thread(s, a), thread(s, a)
    for _ in range(11):
        s.call(0x53, message(one))
    missing = uuid4().hex.encode().ljust(33, b"\0")
    s.call(0x84, ID.pack(two) + uuid4().bytes + missing, 2004)
    ref = upload_ref(db,s)
    twelfth = ID.pack(two) + uuid4().bytes + ref
    receipt = s.call(0x84, twelfth)
    s.call(0x53, message(one), 2008)
    assert s.call(0x84, twelfth) == receipt
    a.call(0xA1, ID.pack(one) + uuid4().bytes + b"\1")
    s.call(0x84, ID.pack(two) + uuid4().bytes + ref, 2007)


def test_cooldown_reports_remaining_seconds_with_configured_threshold(market):
    s, a, _, path, db = market
    db.execute(
        "UPDATE contact_policy SET max_messages=1,window_seconds=3,cooldown_seconds=11"
    )
    db.commit()
    oid = thread(s, a)
    s.call(0x53, message(oid))
    path.write_text(str(NOW + 3))
    s.call(0x53, message(oid))
    s.call(0x53, message(oid), 2008)
    path.write_text(str(NOW + 8))
    assert struct.unpack("!BBI", s.call(0xA0, ID.pack(oid))) == (0, 0, 6)


def test_return_request_can_be_filed_during_existing_open_negotiation(market):
    s, a, _, _, _ = market
    oid = thread(s, a)
    s.call(0xA3, uuid4().bytes + DRAFT.pack(oid, 0, 1, b"512 GB", b""))
    a.call(0x5D, struct.pack("!II", oid, 1))
    accepted = s.call(0x57, struct.pack("!II", oid, 2))
    tid = ID.unpack_from(accepted, 16)[0]
    a.call(0x54, ID.pack(tid))
    s.call(
        0x67,
        struct.pack("!IIB", tid, 0, 1) + uuid4().bytes + text_field("初次反馈", 256),
    )
    returned = a.call(
        0x67,
        struct.pack("!IIB", tid, 1, 6) + uuid4().bytes + text_field("申请退回", 256),
    )
    assert (returned[0], returned[2], ID.unpack_from(returned, 4)[0]) == (1, 1, 2)


def test_normalization_and_rule_revision_without_penalty(market):
    seller, buyer, _, _, db = market
    oid = thread(seller, buyer)
    seller.call(0x53, message(oid, "ＹＯＵ　ＡＲＥ　ＴＲＡＳＨ！"), 2009)
    seller.call(0x53, message(oid, "不要说“你是个废物”，这会伤害对方"))
    before = db.execute("SELECT version FROM contact_rule_version").fetchone()[0]
    db.execute("UPDATE contact_phrase SET enabled=0 WHERE phrase='you are trash'")
    db.commit()
    after = db.execute("SELECT version FROM contact_rule_version").fetchone()[0]
    assert after > before
    seller.call(0x53, message(oid, "you are trash"))
    assert len(db.execute("SELECT id FROM message").fetchall()) == 2


@pytest.mark.asyncio
async def test_harassment_report_preserves_quote_and_blocks_new_entry(tmp_path):
    from test_campus_architecture import Campus, listing, post, success
    from test_web import upload

    campus = Campus(tmp_path)
    async with campus.run():
        seller, buyer = [await campus.sign_in(name) for name in ("seller", "buyer")]

        async def issue(tag):
            item = success(
                await post(
                    seller,
                    "/items",
                    {**listing(title=tag), "images": [await upload(seller)]},
                )
            )
            return item["item_id"]

        item, another = await issue("disk"), await issue("keyboard")
        oid = success(await post(buyer, f"/items/{item}/inquiry"))["offer_id"]
        report = {
            "conversation_id": oid,
            "fact_key": "私聊骚扰",
            "note": "举报原话：你是個廢物",
            "block": True,
        }
        first = success(await post(buyer, "/incidents", report, key="same-report"))
        assert (
            success(await post(buyer, "/incidents", report, key="same-report")) == first
        )
        assert first["case_id"] and first["event_id"]
        assert (
            await post(seller, f"/offers/{oid}/messages", {"text": "hi"})
        ).status_code == 403
        assert (await post(buyer, f"/items/{another}/inquiry")).status_code == 403
        success(await post(buyer, f"/offers/{oid}/contact", {"blocked": False}))
        success(await post(buyer, f"/items/{another}/inquiry"))


def test_failed_receipt_is_atomic_and_prior_replies_survive_restart(
    tmp_path, monkeypatch
):
    from test_move_batch import return_peer

    clock(tmp_path, monkeypatch)
    database = tmp_path / "campus.db"
    with launch(tmp_path) as srv, closing(sqlite3.connect(database)) as db:
        s, a = [ticket_peer(srv, db, n) for n in ("seller", "alice")]
        oid = thread(s, a)
        a.call(0x5D, struct.pack("!II", oid, 0))
        before = a.call(0x5A, struct.pack("!II", oid, 0))
        old = s.call(0xA2, ID.pack(oid))
        assert before[20] == 6 and FROZEN.unpack(old)[1] == 1
        msg = message(oid)
        sent = s.call(0x53, msg)
        block = ID.pack(oid) + uuid4().bytes + bytes([1])
        edit = uuid4().bytes + DRAFT.pack(oid, 1, 1, b"512 GB", b"dent")
        db.execute(
            "CREATE TRIGGER fail_receipt BEFORE INSERT ON contact_receipt BEGIN SELECT RAISE(ABORT,'fault'); END"
        )
        a.call(0xA1, block, 9999)
        s.call(0xA3, edit, 9999)
        assert s.call(0xA2, ID.pack(oid)) == old
        assert a.call(0x5A, struct.pack("!II", oid, 0))[:32] == before[:32]
        assert a.call(0xA0, ID.pack(oid)) == bytes(6)
        assert db.execute("SELECT count(*) FROM contact_delivery").fetchone() == (1,)
        assert db.execute("SELECT count(*) FROM contact_receipt").fetchone() == (0,)
        db.execute("DROP TRIGGER fail_receipt")
        blocked = a.call(0xA1, block)
        edited = s.call(0xA3, edit)
        assert s.call(0x53, msg) == sent
        s.call(0x53, message(oid), 2007)
        assert a.call(0x5A, struct.pack("!II", oid, 0))[20] == 4
    with launch(tmp_path) as srv, closing(sqlite3.connect(database)) as db:
        s, a = [return_peer(srv, db, n) for n in ("seller", "alice")]
        assert a.call(0xA1, block) == blocked and s.call(0xA3, edit) == edited
        assert s.call(0xA2, ID.pack(oid)) == edited
        s.call(0xA3, uuid4().bytes + edit[16:], 2005)
        a.call(0xA1, block[:-1] + b"\x00", 2005)
        s.call(0x53, message(oid), 2007)
        a.call(0xA1, ID.pack(oid) + uuid4().bytes + bytes([0]))
        assert a.call(0xA1, block) == blocked  # replay old receipt, never re-applies it
        assert a.call(0xA0, ID.pack(oid)) == bytes(6)
        s.call(0x53, message(oid))
        assert db.execute("SELECT count(*) FROM contact_receipt").fetchone() == (3,)


def test_failed_message_rolls_back_counter_and_lowering_term_scope_is_impossible(
    market,
):
    s, a, _, _, db = market
    oid = thread(s, a)
    db.execute("UPDATE contact_policy SET max_messages=1")
    db.execute(
        "CREATE TRIGGER fail_message BEFORE INSERT ON message BEGIN SELECT RAISE(ABORT,'fault'); END"
    )
    db.commit()
    s.call(0x53, message(oid), 9999)
    assert db.execute("SELECT count(*) FROM contact_delivery").fetchone() == (0,)
    db.execute("DROP TRIGGER fail_message")
    s.call(0x53, message(oid))
    s.call(0x53, message(oid), 2008)


def test_s06_request_and_48h_reminder_have_distinct_durable_events(market):
    s, a, _, path, db = market
    oid = thread(s, a)
    s.call(0xA3, uuid4().bytes + DRAFT.pack(oid, 0, 1, b"512 GB", b""))
    a.call(0x5D, struct.pack("!II", oid, 1))
    tid = ID.unpack_from(s.call(0x57, struct.pack("!II", oid, 2)), 16)[0]
    a.call(0x54, ID.pack(tid))
    wire = (
        struct.pack("!IIB", tid, 0, 6)
        + uuid4().bytes
        + text_field("申请按约定退回", 256)
    )
    recorded = a.call(0x67, wire)
    assert recorded[:3] == bytes([1, 0, 1])

    def events():
        return db.execute(
            "SELECT kind,count(*) FROM incident_event GROUP BY kind ORDER BY kind"
        ).fetchall()

    assert events() == [("return", 1)]
    path.write_text(str(NOW + 172799))
    s.call(0x91, b"")
    assert events() == [("return", 1)]
    path.write_text(str(NOW + 172800))
    s.call(0x91, b"")
    s.call(0x91, b"")
    assert events() == [("reminder", 1), ("return", 1)]
    assert a.call(0x67, wire) == recorded and a.call(0x66, ID.pack(tid)) == recorded
    assert db.execute(
        "SELECT effect FROM incident WHERE trade=?", (tid,)
    ).fetchone() == (0,)


@pytest.mark.asyncio
async def test_gateway_can_retry_same_unsent_message_after_cooldown_or_unblock(
    tmp_path, monkeypatch
):
    from test_campus_architecture import Campus, inquiry, post, success

    path = clock(tmp_path, monkeypatch)
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        base = await inquiry(seller, buyer)
        with sqlite3.connect(env.database) as db:
            db.execute("UPDATE contact_policy SET max_messages=1")
        await post(buyer, base + "/messages", {"text": "在门口"}, "first")
        text = {"text": "请确认"}
        blocked = await post(buyer, base + "/messages", text, "unchanged")
        assert blocked.status_code == 429
        assert blocked.headers.get("retry-after") == "60"
        path.write_text(str(NOW + 60))
        delivered = success(await post(buyer, base + "/messages", text, "unchanged"))
        assert (
            success(await post(buyer, base + "/messages", text, "unchanged"))
            == delivered
        )
        success(await post(buyer, base + "/contact", {"blocked": True}))
        assert (
            await post(seller, base + "/messages", text, "reply")
        ).status_code == 403
        success(await post(buyer, base + "/contact", {"blocked": False}))
        success(await post(seller, base + "/messages", text, "reply"))


@pytest.mark.asyncio
async def test_staff_only_reads_selected_original_messages_for_claimed_thread(
    tmp_path, monkeypatch
):
    from test_campus_architecture import Campus, inquiry, post, success

    clock(tmp_path, monkeypatch)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    env = Campus(tmp_path)
    async with env.run():
        s, a, staff, b = [
            await env.sign_in(n) for n in ("seller", "alice", "staff", "bob")
        ]
        one = await inquiry(s, a)
        other = await inquiry(s, a)
        oid = int(one.split("/")[-1])
        with sqlite3.connect(env.database) as db:
            db.execute("UPDATE contact_phrase SET enabled=0")
        quoted = success(await post(s, one + "/messages", {"text": "你是個廢物"}))["id"]
        with sqlite3.connect(env.database) as db:
            db.execute("UPDATE contact_phrase SET enabled=1")
        success(await post(a, one + "/messages", {"text": "unselected private note"}))
        other_message = success(
            await post(s, other + "/messages", {"text": "other order private note"})
        )["id"]
        base = {
            "conversation_id": oid,
            "fact_key": "骚扰原话",
            "note": "引用原话供核实",
            "message_ids": [quoted],
            "block": True,
        }
        assert (
            await post(a, "/incidents", {**base, "message_ids": [other_message]})
        ).status_code == 403
        assert not success(await a.get("/api" + one + "/contact"))["blocked_by_me"]
        filed = success(await post(a, "/incidents", base, "message evidence"))
        assert success(await post(a, "/incidents", base, "message evidence")) == filed
        cid = filed["case_id"]
        path = f"/incidents/{cid}"
        assert (await staff.get("/api" + path)).status_code == 403
        assert (await b.get("/api" + path)).status_code == 404
        success(
            await post(
                staff,
                path + "/actions",
                {"action": "claim", "version": filed["version"]},
            )
        )
        detail = success(await staff.get("/api" + path))
        assert detail["events"][0]["messages"] == [
            {
                "message_id": quoted,
                "sender_id": 22,
                "text": "你是個廢物",
                "created": NOW,
            }
        ]
        assert all(
            secret not in str(detail)
            for secret in ("unselected private note", "other order private note")
        )
        assert (
            await post(
                staff,
                path + "/actions",
                {
                    "action": "request_evidence",
                    "target_id": 22,
                    "version": 2,
                    "note": "请补证",
                    "message_ids": [quoted],
                },
            )
        ).status_code in (403, 409, 422)
        assert (
            await post(
                b,
                "/incidents",
                {
                    "item_id": 1,
                    "fact_key": "public",
                    "note": "item",
                    "message_ids": [quoted],
                },
            )
        ).status_code == 403
        with sqlite3.connect(env.database) as db:
            assert db.execute(
                "SELECT count(*) FROM incident_access WHERE case_id=? AND actor=24 AND action='view_message' AND ref=?",
                (cid, str(quoted)),
            ).fetchone() == (1,)
