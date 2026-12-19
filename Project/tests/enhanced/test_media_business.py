"""Real C transactions for declarations, pinned reports and chat retakes."""

import hashlib
import sqlite3
from contextlib import closing
import pytest

from test_campus_architecture import Campus, listing, post, success
from test_evidence_media import upload

pytestmark = pytest.mark.asyncio


async def test_declared_publication_is_immutable_and_replayable(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller = await env.sign_in("seller")
        ref = (await upload(seller, "book.jpg"))["ref"]
        body = {**listing(), "images": [ref], "declarations": {ref: "actual"}}
        first = success(await post(seller, "/items", body, "same"))
        replay = success(await post(seller, "/items", body, "same"))
        assert replay == first
        assert success(await seller.get(f"/api/items/{first['item_id']}"))[
            "declarations"
        ] == {ref: "actual"}
        body["declarations"][ref] = "ai"
        assert (await post(seller, "/items", body, "same")).status_code == 409


async def test_retake_request_response_replay_and_privacy(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer, other = [
            await env.sign_in(n) for n in ("seller", "buyer", "other")
        ]
        ref = (await upload(seller, "book.jpg"))["ref"]
        item = success(await post(seller, "/items", {**listing(), "images": [ref]}))
        oid = success(await post(buyer, f"/items/{item['item_id']}/inquiry"))[
            "offer_id"
        ]
        path = f"/offers/{oid}/media-events"
        same = {"kind": "request", "ref": ref, "note": "能拍清楚封面折痕吗？"}
        req = success(await post(buyer, path, same, "ask"))
        assert "code" not in req
        with closing(sqlite3.connect(env.database)) as db, db:
            assert db.execute("SELECT code FROM media_event WHERE id=?", (req["id"],)).fetchone() == (None,)
            # A pre-upgrade request must also stay code-free in replays and replies.
            db.execute("UPDATE media_event SET code='ABCDEF' WHERE id=?", (req["id"],))
        assert req == success(await post(buyer, path, same, "ask"))
        assert (await post(seller, path, same)).status_code == 403
        private = (await upload(seller, "ssd-256.mp4"))["ref"]
        reply = {
            "kind": "response",
            "ref": ref,
            "request_id": req["id"],
            "attachment_ref": private,
        }
        event = success(await post(seller, path, reply, "reply"))
        assert "code" not in event and event["request_id"] == req["id"]
        assert event == success(await post(seller, path, reply, "reply"))
        assert (
            await post(seller, path, {**reply, "note": "换内容"}, "reply")
        ).status_code == 409
        assert (await other.get("/api" + path)).status_code == 403
        assert (
            await other.get(
                f"/api/media/{private}/play", headers={"Range": "bytes=0-1"}
            )
        ).status_code == 403
    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        rows = success(await buyer.get("/api" + path))["events"]
        assert rows == [req, event] and rows[-1]["attachment_ref"] == private
        assert (await buyer.get(f"/api/media/{private}/play")).status_code == 200


async def test_report_publication_and_deal_freeze(tmp_path):
    from gateway import media_business
    from test_wish_lifecycle import reserve

    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        ref = (await upload(seller, "book.jpg"))["ref"]
        sha = hashlib.sha256(
            (tmp_path / "media" / (ref + ".source")).read_bytes()
        ).hexdigest()
        peer = env.app.state.sessions[seller.cookies["mcm_session"]].peer
        host, port = peer.writer.get_extra_info("peername")

        async def publish_pointer(run_id):
            await media_business.register_report(
                env.database, host, port, ref, sha, "source", run_id
            )

        # Controlled report registration order, independent of live inference results.
        await publish_pointer(100)
        item = success(
            await post(
                seller,
                "/items",
                {**listing(), "images": [ref], "declarations": {ref: "illustration"}},
            )
        )
        tid = await reserve(buyer, seller, item["item_id"])
        await publish_pointer(101)
        await publish_pointer(100)
        assert (await media_business.report_versions(peer, ref))["source_run"] == 101
        frozen = success(await buyer.get(f"/api/trades/{tid}/terms"))["media_checks"]
        assert (
            frozen[0]["source_run"] == 100
            and frozen[0]["declaration"] == "illustration"
        )


async def test_missing_attachment_is_not_accepted_and_replay_survives_missing_file(
    tmp_path,
):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        ref = (await upload(seller, "book.jpg"))["ref"]
        item = success(await post(seller, "/items", {**listing(), "images": [ref]}))
        oid = success(await post(buyer, f"/items/{item['item_id']}/inquiry"))[
            "offer_id"
        ]
        path = f"/offers/{oid}/media-events"
        req = success(
            await post(buyer, path, {"kind": "request", "ref": ref, "note": "请补拍"})
        )
        new = (await upload(seller, "book.jpg"))["ref"]
        file = tmp_path / "media" / (new + ".jpg")
        good = file.read_bytes()
        file.unlink()
        payload = {
            "kind": "response",
            "ref": ref,
            "request_id": req["id"],
            "attachment_ref": new,
        }
        assert (await post(seller, path, payload, "missing")).status_code == 422
        file.write_bytes(good)
        sent = success(await post(seller, path, payload, "committed"))
        file.unlink()
    env.offset += 61
    async with env.run():
        seller = await env.sign_in("seller", "login")
        assert success(await post(seller, path, payload, "committed")) == sent


async def test_move_and_wanted_new_listing_bind_declarations(tmp_path):
    from test_move_out import batch
    from test_wanted import private_wish, publish

    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        ref = (await upload(seller, "book.jpg"))["ref"]
        payload = batch(count=1)
        payload["items"][0].update(images=[ref], declarations={ref: "actual"})
        ids = success(await post(seller, "/move-batches", payload))["item_ids"]
        assert success(await buyer.get(f"/api/items/{ids[0]}"))["declarations"] == {
            ref: "actual"
        }
        wid = await publish(buyer, await private_wish(buyer))
        ref = (await upload(seller, "book.jpg"))["ref"]
        item = {**listing(), "images": [ref], "declarations": {ref: "ai"}}
        receipt = success(
            await post(seller, f"/wanted/{wid}/responses", {"item": item})
        )
        assert success(await buyer.get(f"/api/items/{receipt['item_id']}"))[
            "declarations"
        ] == {ref: "ai"}


async def test_timepoint_only_inside_verified_video(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        photo = (await upload(seller, "book.jpg"))["ref"]
        clip = (await upload(seller, "ssd-256.mp4"))["ref"]
        item = success(
            await post(seller, "/items", {**listing(), "images": [photo, clip]})
        )
        oid = success(await post(buyer, f"/items/{item['item_id']}/inquiry"))[
            "offer_id"
        ]
        path = f"/offers/{oid}/media-events"
        req = {"kind": "request", "note": "拍摄运行画面", "ref": photo, "seconds": 0.0}
        assert not (await post(buyer, path, req)).is_success
        assert not (
            await post(buyer, path, {**req, "ref": clip, "seconds": 30})
        ).is_success
        assert (
            success(await post(buyer, path, {**req, "ref": clip, "seconds": 0.25}))[
                "seconds"
            ]
            == 0.25
        )


async def test_export_pins_order_checks_and_retains_retake_messages(
    tmp_path, monkeypatch
):
    import io
    import json
    import zipfile
    from test_wish_lifecycle import reserve

    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer, staff = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff")
        ]
        ref = (await upload(seller, "book.jpg"))["ref"]
        item = success(
            await post(
                seller,
                "/items",
                {**listing(), "images": [ref], "declarations": {ref: "actual"}},
            )
        )
        tid = await reserve(buyer, seller, item["item_id"])
        order = success(await buyer.get(f"/api/trades/{tid}/terms"))
        oid = order["conversation_id"]
        path = f"/offers/{oid}/media-events"
        req = success(
            await post(buyer, path, {"kind": "request", "ref": ref, "note": "请拍封面"})
        )
        proof = (await upload(seller, "book.jpg"))["ref"]
        ans = success(
            await post(
                seller,
                path,
                {
                    "kind": "response",
                    "ref": ref,
                    "request_id": req["id"],
                    "attachment_ref": proof,
                },
            )
        )
        success(await post(buyer, f"/trades/{tid}/complete"))
        case = success(
            await post(
                buyer,
                "/incidents",
                {
                    "trade_id": tid,
                    "fact_key": "封面",
                    "note": "请核对补拍",
                    "media": [proof],
                },
            )
        )
        cid = case["case_id"]
        assert (
            await staff.get(f"/api/media/{proof}/poster?case_id={cid}")
        ).status_code == 403
        success(
            await post(
                staff,
                f"/incidents/{cid}/actions",
                {"version": case["version"], "action": "claim"},
            )
        )
        assert (
            await staff.get(f"/api/media/{proof}/poster?case_id={cid}")
        ).status_code == 200
        assert (await staff.get(f"/api/offers/{oid}/media-events")).status_code == 403
        with zipfile.ZipFile(
            io.BytesIO((await buyer.get(f"/api/incidents/{cid}/export.zip")).content)
        ) as z:
            report = json.loads(z.read("case.json"))
            assert report["terms"]["media_checks"] == order["media_checks"]
            assert report["media_events"] == [req, ans]


async def test_response_note_inherits_chat_text_rules(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        ref = (await upload(seller, "book.jpg"))["ref"]
        item = success(await post(seller, "/items", {**listing(), "images": [ref]}))
        oid = success(await post(buyer, f"/items/{item['item_id']}/inquiry"))[
            "offer_id"
        ]
        path = f"/offers/{oid}/media-events"
        req = success(
            await post(buyer, path, {"kind": "request", "ref": ref, "note": "请拍封面"})
        )
        proof = (await upload(seller, "book.jpg"))["ref"]
        reply = {
            "kind": "response",
            "ref": ref,
            "request_id": req["id"],
            "attachment_ref": proof,
            "note": "你是个废物",
        }
        res = await post(seller, path, reply)
        assert res.status_code == 409 and "改写" in res.json()["detail"]
        assert success(await buyer.get("/api" + path))["events"] == [req]


async def test_expired_service_tickets_remove_characteristics(tmp_path):
    import sqlite3
    from contextlib import closing
    from gateway.media_business import _report_ticket
    from gateway.media_service import REGISTER, issue_ticket

    env = Campus(tmp_path)
    async with env.run():
        ref, digest = "a" * 32, "b" * 64
        meta = {"kind": "image", "original": True, "source": {"sha256": digest}}
        ticket = issue_ticket(env.database, REGISTER, ref, 1, meta)
        report_ticket = _report_ticket(env.database, ref, digest, "source", 1, meta)
        with closing(sqlite3.connect(env.database)) as db:
            with db:
                db.execute("UPDATE media_ticket SET expires=0 WHERE token=?", (ticket,))
                db.execute(
                    "UPDATE media_report_ticket SET expires=0 WHERE token=?", (report_ticket,)
                )
            issue_ticket(env.database, REGISTER, ref, 1, meta)
            _report_ticket(env.database, ref, digest, "source", 2, meta)
            assert db.execute(
                "SELECT 1 FROM media_characteristics_ticket WHERE token=?", (ticket,)
            ).fetchone() is None
            assert db.execute(
                "SELECT 1 FROM media_report_duration_ticket WHERE token=?", (report_ticket,)
            ).fetchone() is None
