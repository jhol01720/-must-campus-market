import json
import time
from pathlib import Path

import pytest

from gateway.media import MediaStore
from test_campus_architecture import Campus, listing, success

FIX = Path(__file__).parent / "fixtures"


async def upload(client, name):
    return success(
        await client.post(
            "/api/media",
            files={
                "file": (
                    "arbitrary.dat",
                    (FIX / name).read_bytes(),
                    "application/octet-stream",
                )
            },
        )
    )


async def write(client, path, body, key):
    return await client.post("/api" + path, json=body, headers={"x-operation-id": key})


def test_h264_decode_and_original(tmp_path):
    store = MediaStore(tmp_path)
    raw = (FIX / "ssd-256.mp4").read_bytes()
    ref = store.save(raw, 12)
    assert store.metadata(ref)["kind"] == "video"
    assert store.variant(ref, "original").read_bytes() == raw
    assert store.variant(ref, "poster").read_bytes().startswith(b"\xff\xd8")
    assert store.variant(ref, "play").is_file()
    with pytest.raises(ValueError):
        store.save(raw[:80], 12)


@pytest.mark.parametrize(
    ("file", "decoder"), [("book.jpg", "photo"), ("ssd-256.mp4", "video")]
)
def test_source_reader_receives_untouched_bytes_before_conversion(
    tmp_path, monkeypatch, file, decoder
):
    from gateway import media

    raw = (FIX / file).read_bytes()
    calls = []
    original_decoder = getattr(media, decoder)

    def record_decode(data):
        calls.append("decode")
        return original_decoder(data)

    def read_source(data):
        assert data == raw
        calls.append("source")

    monkeypatch.setattr(media, decoder, record_decode)
    store = MediaStore(tmp_path, inspect_source=read_source)
    ref = store.save(raw, 22)
    assert calls == ["source", "decode"]
    assert store.variant(ref, "original").read_bytes() == raw


@pytest.mark.asyncio
async def test_publication_media_required_on_campus(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        owner = await env.sign_in("owner")
        assert (
            await write(owner, "/items", {**listing(), "images": []}, "empty")
        ).status_code == 422


@pytest.mark.asyncio
async def test_public_video_private_clip_replay_cleanup_and_restart(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer, outsider = [
            await env.sign_in(n) for n in ("seller", "buyer", "other")
        ]
        pub = (await upload(seller, "ssd-256.mp4"))["ref"]
        assert (await buyer.get(f"/api/media/{pub}/play")).status_code == 403
        listed = success(
            await write(seller, "/items", {**listing(), "images": [pub]}, "listing")
        )
        assert listed["images"] == [pub]
        part = await outsider.get(
            f"/api/media/{pub}/play", headers={"Range": "bytes=0-15"}
        )
        assert part.status_code == 206 and len(part.content) == 16
        thread = success(
            await write(buyer, f"/items/{listed['item_id']}/inquiry", {}, "question")
        )["offer_id"]
        attachment = (await upload(buyer, "ssd-256.mp4"))["ref"]
        path = f"/offers/{thread}/attachments"
        one = success(await write(buyer, path, {"ref": attachment}, "proof"))
        assert success(await write(buyer, path, {"ref": attachment}, "proof")) == one
        assert (
            await write(buyer, "/items", {**listing(), "images": [attachment]}, "leak")
        ).status_code >= 400
        for variant in ("original", "poster", "play", "info"):
            assert (
                await outsider.get(
                    f"/api/media/{attachment}/{variant}",
                    headers={"Range": "bytes=0-19"},
                )
            ).status_code == 403
            assert (
                await seller.get(f"/api/media/{attachment}/{variant}")
            ).status_code == 200
        assert (await outsider.get(f"/api/images/{attachment}")).status_code == 403
        assert (
            await buyer.delete(
                f"/api/images/{attachment}", headers={"x-operation-id": "del"}
            )
        ).status_code == 409
        for sidecar in (tmp_path / "media").glob("*.json"):
            meta = json.loads(sidecar.read_text())
            meta["created"] = time.time() - 90000
            sidecar.write_text(json.dumps(meta))
        assert (
            success(await write(buyer, "/images/cleanup", {}, "clean"))["removed"] == 0
        )
    env.offset += 61
    async with env.run():
        seller = await env.sign_in("seller", "login")
        messages = success(await seller.get(f"/api/offers/{thread}/conversation"))[
            "messages"
        ]
        assert len(messages) == 1 and messages[0]["attachment"]["ref"] == attachment
        assert (await seller.get(f"/api/media/{attachment}/original")).content == (
            FIX / "ssd-256.mp4"
        ).read_bytes()


@pytest.mark.asyncio
async def test_upload_operation_reconciles_lost_reply_after_restart(tmp_path):
    env = Campus(tmp_path)
    headers = {"x-operation-id": "video-upload"}
    files = {"file": ("evidence.mp4", (FIX / "ssd-256.mp4").read_bytes(), "video/mp4")}
    async with env.run():
        seller = await env.sign_in("seller")
        first = success(await seller.post("/api/media", files=files, headers=headers))
    env.offset += 61
    async with env.run():
        seller = await env.sign_in("seller", "login")
        stranger = await env.sign_in("buyer")
        assert (
            await stranger.get("/api/media-operations/video-upload")
        ).status_code == 404
        assert success(await seller.get("/api/media-operations/video-upload")) == first
        assert (
            success(await seller.post("/api/media", files=files, headers=headers))
            == first
        )
        changed = {
            "file": ("changed.jpg", (FIX / "book.jpg").read_bytes(), "image/jpeg")
        }
        assert (
            await seller.post("/api/media", files=changed, headers=headers)
        ).status_code == 409
        ref = first["ref"]
        assert (
            await seller.delete(
                f"/api/images/{ref}", headers={"x-operation-id": "discard"}
            )
        ).is_success
        assert not list((tmp_path / "media").glob(ref + ".*"))


def sample_video(codec, frames):
    import av
    import io
    from PIL import Image

    f = io.BytesIO()
    with av.open(f, "w", format="mp4") as dest:
        stream = dest.add_stream(codec, rate=1)
        stream.width = 64
        stream.height = 64
        stream.pix_fmt = "yuv420p"
        for _ in range(frames):
            for packet in stream.encode(
                av.VideoFrame.from_image(Image.new("RGB", (64, 64)))
            ):
                dest.mux(packet)
        for packet in stream.encode():
            dest.mux(packet)
    return f.getvalue()


@pytest.mark.parametrize("codec,frames", [("libx264", 31), ("mpeg4", 2)])
def test_bad_video_leaves_no_derivatives(tmp_path, codec, frames):
    store = MediaStore(tmp_path)
    with pytest.raises(ValueError):
        store.save(sample_video(codec, frames), 4)
    assert not list(tmp_path.iterdir())


@pytest.mark.asyncio
async def test_partially_missing_display_is_recorded_across_restart(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller = await env.sign_in("seller")
        video = (await upload(seller, "ssd-256.mp4"))["ref"]
        photo = (await upload(seller, "book.jpg"))["ref"]
        (tmp_path / "media" / (video + ".mp4")).unlink()
        (tmp_path / "media" / (photo + ".json")).unlink()
        for ref in (video, photo):
            assert (
                success(await seller.get(f"/api/media/{ref}/info"))["kind"] == "missing"
            )
    import sqlite3

    with sqlite3.connect(tmp_path / "media" / "health.sqlite3") as log:
        assert sorted(log.execute("SELECT ref,variant FROM missing")) == sorted(
            [(video, "play"), (photo, "metadata")]
        )


@pytest.mark.asyncio
async def test_attachment_link_failure_rolls_back_and_can_be_retried(tmp_path):
    import sqlite3

    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        media = await upload(seller, "book.jpg")
        success(
            await write(
                seller, "/items", {**listing(), "images": [media["ref"]]}, "list"
            )
        )
        success(await write(buyer, "/items/1/inquiry", {}, "ask"))
        proof = (await upload(buyer, "ssd-256.mp4"))["ref"]
        with sqlite3.connect(env.database) as db:
            db.execute(
                "CREATE TRIGGER media_fault BEFORE INSERT ON message_media BEGIN SELECT RAISE(ABORT,'test rollback'); END"
            )
        path = "/offers/1/attachments"
        failure = await write(buyer, path, {"ref": proof}, "proof")
        assert failure.json()["code"] == 9999
        with sqlite3.connect(env.database) as db:
            assert db.execute("SELECT count(*) FROM message").fetchone() == (0,)
            assert db.execute("SELECT count(*) FROM message_media").fetchone() == (0,)
            db.execute("DROP TRIGGER media_fault")
    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        receipt = success(await write(buyer, path, {"ref": proof}, "proof"))
        assert success(await write(buyer, path, {"ref": proof}, "proof")) == receipt
    (tmp_path / "media" / (proof + ".json")).unlink()
    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        assert success(await write(buyer, path, {"ref": proof}, "proof")) == receipt
        assert (await write(buyer, path, {"ref": proof}, "another")).status_code == 422


@pytest.mark.asyncio
async def test_request_cancellation_finishes_registered_upload_with_concurrent_cleanup(
    tmp_path, monkeypatch
):
    import asyncio
    import threading

    env = Campus(tmp_path)
    started, proceed = threading.Event(), threading.Event()
    save = MediaStore.save

    def held_save(self, *args):
        started.set()
        if not proceed.wait(4):
            raise TimeoutError
        return save(self, *args)

    monkeypatch.setattr(MediaStore, "save", held_save)
    async with env.run():
        owner = await env.sign_in("owner")
        key = "cancelled-upload"
        t = asyncio.create_task(
            owner.post(
                "/api/media",
                headers={"x-operation-id": key},
                files={
                    "file": ("book.jpg", (FIX / "book.jpg").read_bytes(), "image/jpeg")
                },
            )
        )
        assert await asyncio.to_thread(started.wait, 4)
        clean = asyncio.create_task(write(owner, "/images/cleanup", {}, "cleanup"))
        t.cancel()
        proceed.set()
        with pytest.raises(asyncio.CancelledError):
            await t
        success(await clean)
        receipt = success(await owner.get("/api/media-operations/" + key))
        ref = receipt["ref"]
        assert success(await owner.get(f"/api/media/{ref}/info"))["kind"] == "image"


@pytest.mark.asyncio
async def test_conversation_report_may_cite_only_that_threads_attachment(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        for n in (1, 2):
            pub = (await upload(seller, "book.jpg"))["ref"]
            success(
                await write(
                    seller, "/items", {**listing(), "images": [pub]}, f"list{n}"
                )
            )
            success(await write(buyer, f"/items/{n}/inquiry", {}, f"ask{n}"))
        proof = (await upload(seller, "ssd-256.mp4"))["ref"]
        success(await write(seller, "/offers/1/attachments", {"ref": proof}, "attach"))
        data = {"fact_key": "message", "note": "核实该对话附件", "media": [proof]}
        assert (
            await write(buyer, "/incidents", {**data, "conversation_id": 2}, "wrong")
        ).status_code == 403
        assert (
            await write(buyer, "/incidents", {**data, "conversation_id": 1}, "correct")
        ).is_success


def test_truncated_playback_file_cannot_be_bound_after_restart(tmp_path):
    store = MediaStore(tmp_path)
    ref = store.save((FIX / "ssd-256.mp4").read_bytes(), 15)
    store.variant(ref, "play").write_bytes(b"partial")
    reopened = MediaStore(tmp_path)
    with pytest.raises(ValueError, match="文件缺失"):
        reopened.owned([ref], 15)
    assert reopened.display_kind(ref) == "missing"


@pytest.mark.asyncio
async def test_mismatched_storage_owner_is_not_served(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller = await env.sign_in("seller")
        ref = (await upload(seller, "book.jpg"))["ref"]
        sidecar = tmp_path / "media" / (ref + ".json")
        metadata = json.loads(sidecar.read_text())
        metadata["user_id"] += 1
        sidecar.write_text(json.dumps(metadata))
        assert (await seller.get("/api/media/" + ref + "/original")).status_code == 404


@pytest.mark.asyncio
async def test_startup_gc_without_owner_login_respects_private_and_public_links(
    tmp_path, monkeypatch
):
    import asyncio
    import os
    from gateway.protocol import Peer, MarketError

    env = Campus(tmp_path)
    root = tmp_path / "media"
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        published = (await upload(seller, "book.jpg"))["ref"]
        success(
            await write(seller, "/items", {**listing(), "images": [published]}, "post")
        )
        success(await write(buyer, "/items/1/inquiry", {}, "chat"))
        attached = (await upload(buyer, "ssd-256.mp4"))["ref"]
        success(
            await write(buyer, "/offers/1/attachments", {"ref": attached}, "attachment")
        )
        draft = (await upload(buyer, "book.jpg"))["ref"]
    before = time.time() - 90000
    orphan = "0" * 32
    (root / (orphan + ".json.partial")).write_text("incomplete")
    (root / (orphan + ".source")).write_bytes(b"partial")
    for f in root.iterdir():
        if f.suffix == ".json":
            m = json.loads(f.read_text())
            m["created"] = before
            f.write_text(json.dumps(m))
        os.utime(f, (before, before))
    real = Peer.call
    discarded = []

    async def lose(self, kind, payload=b""):
        result = await real(self, kind, payload)
        if kind == 0x85 and result == b"\x01":
            discarded.append(True)
            raise MarketError(503, "lost reply", True)
        return result

    with monkeypatch.context() as local:
        local.setattr(Peer, "call", lose)
        async with env.run():
            for _ in range(50):
                if discarded:
                    break
                await asyncio.sleep(0.02)
            assert discarded and (root / (draft + ".jpg")).is_file()
    async with env.run():
        for _ in range(100):
            if not list(root.glob(draft + ".*")) and not list(root.glob(orphan + ".*")):
                break
            await asyncio.sleep(0.02)
        assert not list(root.glob(draft + ".*")) and not list(root.glob(orphan + ".*"))
        for ref in (published, attached):
            assert (root / (ref + ".source")).is_file() and (
                root / (ref + ".jpg")
            ).is_file()


@pytest.mark.asyncio
async def test_media_access_grant_contains_no_owner_identifier(tmp_path):
    from gateway.protocol import field

    env = Campus(tmp_path)
    async with env.run():
        seller = await env.sign_in("seller")
        ref = (await upload(seller, "book.jpg"))["ref"]
        peer = env.app.state.sessions[seller.cookies["mcm_session"]].peer
        assert await peer.call(0x82, field(ref, 33) + bytes(4)) == b""


@pytest.mark.asyncio
async def test_actual_lost_verification_reply_reconciles_bound_bytes_after_restart(
    tmp_path, monkeypatch
):
    from gateway.protocol import MarketError, Peer
    import sqlite3

    env = Campus(tmp_path)
    real = Peer.call

    async def drop(self, kind, payload=b""):
        answer = await real(self, kind, payload)
        if kind == 0x86:
            raise MarketError(503, "lost verification reply", uncertain=True)
        return answer

    data = {"file": ("clip.mp4", (FIX / "ssd-256.mp4").read_bytes(), "video/mp4")}
    key = {"x-operation-id": "interrupted-verification"}
    async with env.run():
        owner = await env.sign_in("owner")
        with monkeypatch.context() as local:
            local.setattr(Peer, "call", drop)
            failed = await owner.post("/api/media", headers=key, files=data)
        assert failed.status_code == 503 and failed.json()["uncertain"]
    env.offset += 61
    async with env.run():
        owner = await env.sign_in("owner", "login")
        receipt = success(
            await owner.get("/api/media-operations/interrupted-verification")
        )
        assert (
            success(await owner.post("/api/media", headers=key, files=data)) == receipt
        )
        with sqlite3.connect(env.database) as db:
            assert db.execute("SELECT count(*) FROM media_verified").fetchone() == (1,)
            assert db.execute("SELECT count(*) FROM media_ticket").fetchone() == (0,)


def test_supported_aac_audio_survives_playback_remux(tmp_path):
    import av
    import io
    from PIL import Image

    out = io.BytesIO()
    with av.open(out, "w", format="mp4") as dst:
        picture = dst.add_stream("libx264", rate=1)
        picture.width = 64
        picture.height = 64
        picture.pix_fmt = "yuv420p"
        sound = dst.add_stream("aac", rate=48000)
        sound.layout = "mono"
        for packet in picture.encode(
            av.VideoFrame.from_image(Image.new("RGB", (64, 64)))
        ):
            dst.mux(packet)
        for packet in picture.encode():
            dst.mux(packet)
        for _ in range(48):
            frame = av.AudioFrame(format="fltp", layout="mono", samples=1024)
            frame.sample_rate = 48000
            frame.planes[0].update(bytes(4096))
            for packet in sound.encode(frame):
                dst.mux(packet)
        for packet in sound.encode():
            dst.mux(packet)
    store = MediaStore(tmp_path)
    ref = store.save(out.getvalue(), 1)
    with av.open(str(store.variant(ref, "play"))) as playback:
        assert [s.codec_context.name for s in playback.streams] == ["h264", "aac"]
        assert any(isinstance(frame, av.AudioFrame) for frame in playback.decode())
