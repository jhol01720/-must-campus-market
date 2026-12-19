import hashlib
import io
import json

import pytest
from PIL import Image

from gateway.media import MediaStore
from test_campus_architecture import Campus, listing, post, success


@pytest.mark.asyncio
async def test_browse_badge_and_own_conversation(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = await env.sign_in("seller"), await env.sign_in("buyer")
        success(await post(buyer, "/wishes", {"keywords": "book"}))
        success(
            await post(
                seller,
                "/items",
                listing(title="book"),
            )
        )
        assert success(await buyer.get("/api/catalog")).get("notice_count") == 1
        assert success(await buyer.get("/api/items/1")).get("active_offer_id") is None
        thread = success(await post(buyer, "/items/1/inquiry"))["offer_id"]
        assert success(await buyer.get("/api/items/1")).get("active_offer_id") == thread
        assert success(await seller.get("/api/items/1")).get("active_offer_id") is None
        success(await post(buyer, "/notices/1/close"))
        assert success(await buyer.get("/api/exchanges")).get("notice_count") == 0


def test_upload_records_only_nonidentifying_source_facts_before_transcoding(tmp_path):
    store = MediaStore(tmp_path)
    photo = Image.new("RGB", (12, 11), "red")
    out = io.BytesIO()
    exif = Image.Exif()
    exif[305] = "private editor name"
    exif[315] = "private student number"
    photo.save(out, format="JPEG", exif=exif)
    raw = out.getvalue()
    ref = store.save(raw, 22)
    saved = store.metadata(ref)
    source = saved.get("source", {})
    assert source.get("sha256") == hashlib.sha256(raw).hexdigest()
    assert source.get("format") == "JPEG" and source.get("has_editor_tag") is True
    assert "private" not in json.dumps(saved)
    with Image.open(store.path(ref)) as public:
        assert not public.getexif()


@pytest.mark.asyncio
async def test_mismatched_campus_service_refuses_code_before_email(tmp_path):
    import httpx
    from gateway.app import create_app
    from gateway.identity import StudentIdentity
    from transaction_support import Server
    from test_campus_architecture import SERVER

    wrong = Campus(tmp_path / "wrong")
    with Server(
        SERVER, tmp_path / "right", extra_args=["--database", tmp_path / "right/db"]
    ) as actual:
        async with wrong.run():
            app = create_app(
                port=actual.port,
                media_root=tmp_path / "media",
                identity=StudentIdentity(wrong.database, deliver=wrong.deliver),
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url="http://testserver",
                headers={"x-mcm-client": "web"},
            ) as client:
                result = await post(
                    client,
                    "/auth/challenges",
                    {
                        "email": "alice@student.must.edu.mo",
                        "purpose": "register",
                        "username": "Alice",
                    },
                )
                assert result.status_code == 503 and not wrong.mail


@pytest.mark.asyncio
async def test_retry_rolled_back_message_and_replay_without_original_file(tmp_path):
    import sqlite3
    from test_web import photo

    env = Campus(tmp_path)
    async with env.run():
        seller, buyer = await env.sign_in("seller"), await env.sign_in("buyer")
        upload = success(
            await seller.post(
                "/api/images", files={"file": ("e.jpg", photo(), "image/jpeg")}
            )
        )
        payload = {
            "title": "book",
            "price_cents": 4000,
            "city": "macau",
            "images": [upload["ref"]],
        }
        original = success(await post(seller, "/items", payload, "lost-reply"))
        success(await post(buyer, "/items/1/inquiry"))
        with sqlite3.connect(env.database) as db:
            db.execute(
                "CREATE TRIGGER refuse_message BEFORE INSERT ON message BEGIN SELECT RAISE(ABORT,'offline'); END"
            )
        path = "/offers/1/messages"
        assert (await post(buyer, path, {"text": "ok"}, "try-1")).status_code >= 400
        with sqlite3.connect(env.database) as db:
            db.execute("DROP TRIGGER refuse_message")
        assert success(await post(buyer, path, {"text": "ok"}, "try-1")) == {"id": 1}
        success(await post(seller, "/logout"))
        env.offset += 61
        seller = await env.sign_in("seller", "login")
        env.app.state.media.path(upload["ref"]).unlink()
        assert success(await post(seller, "/items", payload, "lost-reply")) == original


def test_startup_preserves_unrelated_sqlite_database(tmp_path):
    import sqlite3
    from test_campus_architecture import SERVER
    from transaction_support import Server

    unrelated = tmp_path / "another.sqlite3"
    with sqlite3.connect(unrelated) as db:
        db.execute("CREATE TABLE sentinel(value)")
        db.execute("INSERT INTO sentinel VALUES('keep')")
    with pytest.raises(AssertionError, match="server exited"):
        with Server(
            SERVER, tmp_path / "isolated", extra_args=["--database", unrelated]
        ):
            pass
    with sqlite3.connect(unrelated) as db:
        assert db.execute("SELECT * FROM sentinel").fetchall() == [("keep",)]
        assert (
            db.execute("SELECT name FROM sqlite_master WHERE name='core'").fetchall()
            == []
        )
