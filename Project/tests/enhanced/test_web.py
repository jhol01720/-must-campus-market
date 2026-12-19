"""Real C + ASGI integration. Vision substitutes here are explicitly test-only."""

import asyncio
import io
import os
import struct
import uuid
from contextlib import AsyncExitStack
from pathlib import Path
import httpx
import pytest
import pytest_asyncio
from PIL import Image, ImageDraw
from gateway.app import create_app
from gateway.protocol import Peer, MarketError, field
from gateway.vision import Draft
from transaction_support import Server

ROOT = Path(__file__).resolve().parents[2]


class DisabledVision:
    enabled = False

    async def describe(self, paths):
        raise ValueError("图片识别尚未配置，可以直接手填发布")


class TestVision:
    """Deterministic test substitute; never used in app defaults or real demo."""

    enabled = True

    async def describe(self, paths):
        await asyncio.sleep(0.02)
        return Draft(title="测试草稿", description="仅用于异步流程测试。")


def photo(color="teal"):
    image = Image.new("RGB", (320, 240), "#eeeeec")
    draw = ImageDraw.Draw(image)
    draw.rectangle((85, 45, 235, 210), fill=color)
    draw.text((110, 90), "BOOK", fill="white")
    output = io.BytesIO()
    image.save(output, "JPEG")
    return output.getvalue()


async def login(client, username):
    r = await client.post(
        "/api/login", json={"username": username, "password": "test123"}
    )
    assert r.status_code == 200, r.text
    return r.json()


async def post(client, path, payload=None, key=None):
    return await client.post(
        "/api" + path,
        json=payload or {},
        headers={"x-operation-id": key or str(uuid.uuid4())},
    )


async def upload(client, color="teal"):
    r = await client.post(
        "/api/images", files={"file": ("book.jpg", photo(color), "image/jpeg")}
    )
    assert r.status_code == 200, r.text
    return r.json()["ref"]


@pytest_asyncio.fixture
async def env(tmp_path):
    with Server(
        ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"), tmp_path / "server"
    ) as server:
        app = create_app(
            course_mode=True,
            port=server.port, media_root=tmp_path / "media", vision=TestVision()
        )
        async with app.router.lifespan_context(app), AsyncExitStack() as stack:
            clients = []
            for _ in range(3):
                clients.append(
                    await stack.enter_async_context(
                        httpx.AsyncClient(
                            transport=httpx.ASGITransport(app=app),
                            base_url="http://testserver",
                            headers={"x-mcm-client": "web"},
                        )
                    )
                )
            for client, name in zip(
                clients, ["user1", "user2", "user3"]
            ):
                await login(client, name)
            yield app, server, clients, tmp_path


@pytest.mark.asyncio
async def test_real_trade_images_wish_close_and_replay(env):
    app, server, (seller, buyer, other), tmp = env
    rule = await post(buyer, "/wishes", {"keywords": "台灯", "max_price": 8000})
    assert rule.status_code == 200, rule.text
    second = await post(buyer, "/wishes", {"keywords": "白色", "max_price": 0})
    assert second.status_code == 200
    a, b = await upload(seller), await upload(seller, "orange")
    assert (await buyer.get("/api/images/" + a)).status_code == 403
    payload = {
        "title": "白色台灯",
        "description": "可见白色外壳。",
        "price_cents": 6000,
        "images": [b, a],
    }
    assert (await post(buyer, "/items", payload)).status_code == 403
    key = str(uuid.uuid4())
    one, two = await asyncio.gather(
        post(seller, "/items", payload, key), post(seller, "/items", payload, key)
    )
    assert one.status_code == two.status_code == 200, (one.text, two.text)
    assert one.json()["item_id"] == two.json()["item_id"]
    iid = one.json()["item_id"]
    state = (await buyer.get("/api/market")).json()
    assert len(state["items"]) == 1
    assert state["items"][0]["images"] == [b, a]
    assert len(state["notices"]) == 1 and len(state["notices"][0]["rules"]) == 2
    assert (await buyer.get("/api/images/" + a)).status_code == 200
    assert (
        await post(
            other, "/notices/" + str(state["notices"][0]["notification_id"]) + "/close"
        )
    ).status_code == 403
    assert (
        await post(
            buyer, "/notices/" + str(state["notices"][0]["notification_id"]) + "/close"
        )
    ).status_code == 200
    assert not (await buyer.get("/api/market")).json()["notices"]
    own = await post(buyer, f"/items/{iid}/offers", {"price_cents": 5500})
    assert own.status_code == 200
    loser = await post(other, f"/items/{iid}/offers", {"price_cents": 5000})
    assert loser.status_code == 200
    assert (
        await post(seller, f"/offers/{loser.json()['offer_id']}/reject")
    ).status_code == 200
    oid = own.json()["offer_id"]
    base = f"/offers/{oid}"
    assert (await other.get("/api" + base + "/conversation")).status_code == 403
    assert (await post(other, base + "/messages", {"text":"你好"})).status_code == 403
    assert (await post(other, base + "/agree")).status_code == 403
    assert (await post(seller, base + "/accept")).status_code == 409
    key = str(uuid.uuid4())
    sent = await post(buyer, base + "/messages", {"text":"图书馆门口见？"}, key)
    assert sent.status_code == 200, sent.text
    assert (await post(seller, base + "/messages", {"text":"可以，六点见。"})).status_code == 200
    await post(buyer, "/logout")
    await login(buyer, "user2")
    assert (await post(buyer, base + "/messages", {"text":"图书馆门口见？"}, key)).json() == sent.json()
    thread = (await buyer.get("/api" + base + "/conversation")).json()
    assert [m["text"] for m in thread["messages"]] == ["图书馆门口见？", "可以，六点见。"]
    for _ in range(2):
        first = await post(buyer, base + "/agree")
        assert first.status_code == 200 and first.json()["trade_id"] == 0
    assert not (await seller.get("/api/market")).json()["trades"]
    accepted = await post(seller, base + "/agree")
    assert accepted.status_code == 200, accepted.text
    tid = accepted.json()["trade_id"]
    assert tid and (await buyer.get("/api/market")).json()["trades"][0]["state"] == 2
    assert (await post(other, f"/trades/{tid}/complete")).status_code == 403
    assert (await post(seller, f"/trades/{tid}/confirm")).status_code == 403
    for _ in range(2):
        assert (await post(buyer, f"/trades/{tid}/complete")).json()["state"] == 3
    assert (await post(buyer, base + "/messages", {"text":"结束"})).status_code == 409
    assert server.snapshot.read_bytes()[5] == 3
    await post(buyer, "/logout")
    await login(buyer, "user2")
    assert not (await buyer.get("/api/market")).json()["notices"]


@pytest.mark.asyncio
async def test_v1_migration_and_restart(tmp_path):
    directory = tmp_path / "server"
    media_root = tmp_path / "media"
    with Server(
        ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"), directory
    ) as server:
        legacy = server.peer("user1")
        legacy.post(title="旧版教材")
        legacy.close()
        original = server.snapshot.read_bytes()
        assert original[5] == 1
        app = create_app(
            course_mode=True,
            port=server.port, media_root=media_root, vision=DisabledVision()
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url="http://testserver",
                headers={"x-mcm-client": "web"},
            ) as c,
        ):
            await login(c, "user1")
            ref = await upload(c)
            assert (
                await post(
                    c,
                    "/items",
                    {
                        "title": "新版教材",
                        "description": "有图片",
                        "price_cents": 2500,
                        "images": [ref],
                    },
                )
            ).status_code == 200
            assert (
                server.snapshot.with_suffix(".snapshot.v1.bak").read_bytes() == original
            )
    with Server(
        ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"), directory
    ) as server:
        app = create_app(
            course_mode=True,
            port=server.port, media_root=media_root, vision=DisabledVision()
        )
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app),
                base_url="http://testserver",
                headers={"x-mcm-client": "web"},
            ) as c,
        ):
            await login(c, "user2")
            state = (await c.get("/api/market")).json()
            assert len(state["items"]) == 2 and state["items"][1]["images"] == [ref]
            assert (await c.get("/api/images/" + ref)).status_code == 200


@pytest.mark.parametrize(("count", "expected"), [(0, 200), (1, 200), (3, 200), (4, 422)])
@pytest.mark.asyncio
async def test_publish_photo_count_boundaries(env, count, expected):
    _, _, (seller, buyer, _), _ = env
    refs = [await upload(seller) for _ in range(count)]
    before = (await buyer.get("/api/market")).json()["items"]
    response = await post(seller, "/items", {
        "title": "台灯", "price_cents": 100, "images": refs,
    })
    assert response.status_code == expected, response.text
    after = (await buyer.get("/api/market")).json()["items"]
    if expected == 200:
        assert len(after) == len(before) + 1
        published = next(item for item in after if item["item_id"] == response.json()["item_id"])
        assert published["images"] == refs
    else:
        assert after == before


@pytest.mark.asyncio
async def test_input_and_identity_boundaries(env):
    app, server, (s, b, o), tmp = env
    assert (
        await post(
            s,
            "/items",
            {"title": "灯" * 22, "description": "", "price_cents": 100, "images": []},
        )
    ).status_code == 422
    assert (
        await post(
            s,
            "/items",
            {"title": "灯", "description": "", "price_cents": 1.5, "images": []},
        )
    ).status_code == 422
    assert (
        await s.post("/api/images", files={"file": ("not.jpg", b"hello", "image/jpeg")})
    ).status_code == 422
    assert (
        await s.post(
            "/api/images",
            files={"file": ("huge.jpg", b"x" * (5 * 1024 * 1024 + 1), "image/jpeg")},
        )
    ).status_code == 422
    assert (
        await post(s, "/wishes", {"keywords": "   ", "max_price": 0})
    ).status_code == 422
    assert (
        await s.post("/api/logout", headers={"origin": "https://untrusted.example"})
    ).status_code == 403
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
        headers={"x-mcm-client": "web"},
    ) as new:
        assert (await new.get("/api/market")).status_code == 401
        duplicate = await new.post(
            "/api/login", json={"username": "user1", "password": "test123"}
        )
        assert duplicate.status_code == 409
        # A second browser tab shares the same authenticated C connection.
        new.cookies.update(s.cookies)
        a, z = await asyncio.gather(s.get("/api/market"), new.get("/api/market"))
        assert a.status_code == z.status_code == 200 and len(app.state.sessions) == 3


@pytest.mark.asyncio
async def test_vision_jobs_and_manual_fallback(env):
    app, server, (s, b, o), tmp = env
    ref = await upload(s)
    assert (
        await post(b, "/vision", {"images": [ref], "draft_id": "other", "version": 1})
    ).status_code == 403
    r = await post(s, "/vision", {"images": [ref], "draft_id": "draft", "version": 4})
    assert r.status_code == 200
    jid = r.json()["job_id"]
    assert (await b.get("/api/vision/" + jid)).status_code == 404
    for _ in range(30):
        r = await s.get("/api/vision/" + jid)
        if r.json()["status"] != "pending":
            break
        await asyncio.sleep(0.01)
    assert r.json()["status"] == "done" and r.json()["version"] == 4
    # Separate real application configured without a model is tested below.
    app.state.vision.enabled = False

    async def unavailable(paths):
        raise ValueError("本地模型不可用，可手填")

    app.state.vision.describe = unavailable
    failed = await post(
        s, "/vision", {"images": [ref], "draft_id": "fallback", "version": 1}
    )
    await asyncio.sleep(0.02)
    status = await s.get("/api/vision/" + failed.json()["job_id"])
    assert status.json()["status"] == "failed"
    result = await post(
        s,
        "/items",
        {
            "title": "手动发布",
            "description": "手工填写",
            "price_cents": 100,
            "images": [ref],
        },
    )
    assert result.status_code == 200


@pytest.mark.asyncio
async def test_matching_offline_stop_restart_and_price(env):
    app, server, (s, b, o), tmp = env
    first = await post(b, "/wishes", {"keywords": "台灯 WHITE", "max_price": 8000})
    rid = first.json()["rule_id"]
    await post(b, "/logout")
    for title, price in [
        ("台灯 white", 8000),
        ("台灯 white", 8001),
        ("台灯 black", 5000),
    ]:
        assert (
            await post(
                s, "/items", {"title": title, "description": "", "price_cents": price}
            )
        ).status_code == 200
    await login(b, "user2")
    state = (await b.get("/api/market")).json()
    assert len(state["notices"]) == 1
    assert (await post(b, f"/wishes/{rid}", {"enabled": False})).status_code == 200
    await post(s, "/items", {"title": "台灯 WHITE", "price_cents": 5000})
    assert len((await b.get("/api/market")).json()["notices"]) == 1
    assert (await post(b, f"/wishes/{rid}", {"enabled": True})).status_code == 200
    assert len((await b.get("/api/market")).json()["notices"]) == 1
    await post(b, "/items", {"title": "台灯 WHITE", "price_cents": 5000})
    assert len((await b.get("/api/market")).json()["notices"]) == 1


@pytest.mark.asyncio
async def test_peer_late_reply_closes_connection():
    async def delayed(reader, writer):
        try:
            await reader.read(1024)
            await asyncio.sleep(0.15)
            writer.write(struct.pack("!IBBHII", 0x4D434D31, 1, 0x10, 1, 1, 0))
            await writer.drain()
        except (ConnectionError, asyncio.CancelledError):
            pass
        finally:
            writer.close()
            await writer.wait_closed()

    server = await asyncio.start_server(delayed, "127.0.0.1", 0)
    async with server:
        r, w = await asyncio.open_connection(
            "127.0.0.1", server.sockets[0].getsockname()[1]
        )
        peer = Peer(r, w, timeout=0.02)
        with pytest.raises(MarketError) as error:
            await peer.call(0x10, b"")
        assert error.value.uncertain and peer.closed
        with pytest.raises(MarketError) as error:
            await peer.call(0x11, b"")
        assert error.value.code == 1002
        await asyncio.sleep(0.2)


@pytest.mark.asyncio
async def test_closed_notice_survives_restart_and_save_failure(tmp_path, monkeypatch):
    directory = tmp_path / "server"
    with Server(
        ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"), directory
    ) as server:
        seller = await Peer.connect("127.0.0.1", server.port, "user1", "test123")
        buyer = await Peer.connect("127.0.0.1", server.port, "user2", "test123")
        await buyer.call(0x40, field("台灯", 64) + struct.pack("!I", 8000))
        await seller.call(
            0x10, field("台灯", 64) + field("", 256) + struct.pack("!I", 6000)
        )
        notices = await buyer.records("notices")
        assert len(notices) == 1
        await buyer.call(0x44, struct.pack("!I", notices[0]["notification_id"]))
        await seller.close()
        await buyer.close()
        preserved = server.snapshot.read_bytes()
    monkeypatch.setenv("MCM_TEST_SNAPSHOT_FAULT", "rename")
    with Server(
        ROOT
        / os.getenv("MCM_TEST_FAULT_SERVER", "build/tests/server-persistence-fault"),
        directory,
    ) as server:
        seller = await Peer.connect("127.0.0.1", server.port, "user1", "test123")
        buyer = await Peer.connect("127.0.0.1", server.port, "user2", "test123")
        assert not await buyer.records("notices")
        assert len(await buyer.records("notices", include_closed=True)) == 1
        with pytest.raises(MarketError) as error:
            await seller.call(
                0x10, field("台灯二", 64) + field("", 256) + struct.pack("!I", 6000)
            )
        assert error.value.code == 9999
        assert server.snapshot.read_bytes() == preserved
        assert len(await buyer.records("items")) == 1
        assert len(await buyer.records("notices", include_closed=True)) == 1
        result = await seller.call(
            0x10, field("台灯三", 64) + field("", 256) + struct.pack("!I", 6000)
        )
        assert struct.unpack("!I", result[:4])[0] == 2
        assert len(await buyer.records("notices")) == 1
        await seller.close()
        await buyer.close()


@pytest.mark.asyncio
async def test_expanded_pagination_and_reference_discard(env):
    app, server, (s, b, o), tmp = env
    a = await upload(s)
    assert (
        await s.delete(
            "/api/images/" + a, headers={"x-operation-id": str(uuid.uuid4())}
        )
    ).status_code == 200
    assert (await s.get("/api/images/" + a)).status_code == 404
    await post(b, "/wishes", {"keywords": "教材"})
    for i in range(18):
        r = await post(s, "/items", {"title": f"教材 {i}", "price_cents": 100})
        assert r.status_code == 200, r.text
    r = await b.get("/api/market")
    assert r.status_code == 200, r.text
    data = r.json()
    assert len(data["items"]) == 18 and len(data["notices"]) == 18
    assert len({i["item_id"] for i in data["items"]}) == 18


@pytest.mark.asyncio
async def test_local_vision_refuses_cloud_and_ignores_paid_keys(monkeypatch):
    from gateway.vision import Vision

    monkeypatch.setenv("OPENAI_API_KEY", "never-used-test-key")
    monkeypatch.setenv("OLLAMA_API_KEY", "also-never-used-test-key")
    monkeypatch.delenv("MCM_OLLAMA_HOST", raising=False)
    monkeypatch.delenv("MCM_VISION_MODEL", raising=False)
    vision = Vision()
    assert vision.host == "http://127.0.0.1:11435"
    assert vision.client._client.headers["authorization"] == "local-only"
    await vision.close()
    monkeypatch.setenv("MCM_OLLAMA_HOST", "https://ollama.com")
    with pytest.raises(ValueError):
        Vision()
    monkeypatch.setenv("MCM_OLLAMA_HOST", "http://127.0.0.1:11435")
    monkeypatch.setenv("MCM_VISION_MODEL", "qwen3-vl:235b-cloud")
    with pytest.raises(ValueError):
        Vision()


@pytest.mark.asyncio
async def test_expired_upload_cleanup_retains_associated_images(env):
    import json
    import time

    app, server, (s, b, o), tmp = env
    used, unused = await upload(s), await upload(s, "orange")
    assert (
        await post(
            s, "/items", {"title": "已关联图片", "price_cents": 100, "images": [used]}
        )
    ).status_code == 200
    for ref in (used, unused):
        meta = app.state.media.root / f"{ref}.json"
        data = json.loads(meta.read_text())
        data["created"] = time.time() - 90000
        meta.write_text(json.dumps(data))
    assert (await post(b, "/images/cleanup")).json()["removed"] == 0
    assert (await post(s, "/images/cleanup")).json()["removed"] == 1
    assert (
        app.state.media.path(used).exists()
        and not app.state.media.path(unused).exists()
    )


@pytest.mark.asyncio
async def test_deal_roles_restart_and_competing_consents(tmp_path):
    directory = tmp_path / "server"
    for phase in (0, 1, 2):
        with Server(ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"), directory) as server:
            app = create_app(course_mode=True, port=server.port, media_root=tmp_path / "media", vision=DisabledVision())
            async with app.router.lifespan_context(app), AsyncExitStack() as stack:
                clients = []
                for name in ("user2", "user1", "user3"):
                    c = await stack.enter_async_context(httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                         base_url="http://testserver", headers={"x-mcm-client": "web"}))
                    await login(c, name)
                    clients.append(c)
                seller, buyer, rival = clients
                path = "/offers/1"
                if phase == 0:
                    await post(seller, "/items", {"title":"台灯", "price_cents":4000, "images":[]})
                    for c in (buyer, rival):
                        await post(c, "/items/1/offers", {"price_cents":3800})
                    for i in range(17):
                        assert (await post(seller, path + "/messages", {"text":f"细节 {i}"})).status_code == 200
                    assert (await post(seller, path + "/agree")).json()["trade_id"] == 0
                    assert (await post(seller, "/offers/2/agree")).json()["trade_id"] == 0
                elif phase == 1:
                    page = (await buyer.get("/api" + path + "/conversation")).json()
                    assert page["seller_agreed"] and not page["buyer_agreed"] and page["more"]
                    cursor = page["messages"][-1]["id"]
                    tail = (await buyer.get("/api" + path + f"/conversation?after={cursor}")).json()
                    assert [m["text"] for m in page["messages"]+tail["messages"]] == [f"细节 {i}" for i in range(17)]
                    results = await asyncio.gather(post(buyer, path + "/agree"), post(rival, "/offers/2/agree"))
                    assert sorted(r.status_code for r in results) == [200, 409]
                    trades = (await seller.get("/api/market")).json()["trades"]
                    assert len(trades) == 1 and trades[0]["state"] == 2
                else:
                    trade = (await seller.get("/api/market")).json()["trades"][0]
                    winner = buyer if trade["buyer_id"] == 1 else rival
                    assert (await post(seller, "/trades/1/complete")).status_code == 403
                    assert (await post(winner, "/trades/1/complete")).json()["state"] == 3


@pytest.mark.asyncio
async def test_web_and_cli_can_agree_to_same_price(env):
    _, server, (seller, buyer, _), _ = env
    await post(seller, "/items", {"title":"台灯","price_cents":4000,"images":[]})
    await post(buyer, "/items/1/offers", {"price_cents":3800})
    assert (await post(seller, "/offers/1/agree")).json()["trade_id"] == 0
    await post(buyer, "/logout")
    client = await asyncio.create_subprocess_exec(
        str(ROOT / os.getenv("MCM_TEST_CLIENT", "bin/mcm-client")), "127.0.0.1", str(server.port),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    output, _ = await asyncio.wait_for(client.communicate(b"login\nuser2\ntest123\nagree 1\nconfirm 1\nquit\n"),5)
    assert client.returncode == 0 and b"AGREE_OK offer_id=1" in output, output
    assert b"CONFIRM_OK trade_id=1" in output
    assert (await seller.get("/api/market")).json()["trades"][0]["state"] == 3


@pytest.mark.asyncio
async def test_inquiry_repricing_relist_and_restart(env, tmp_path):
    _, server, (seller, buyer, other), _ = env
    ref = await upload(seller)
    await post(seller, "/items", {"title": "台灯", "price_cents": 4000, "images": [ref]})
    assert (await post(seller, "/items/1/inquiry")).status_code == 403
    inquiries = await asyncio.gather(*(post(buyer, "/items/1/inquiry") for _ in range(2)))
    assert all(r.json()["offer_id"] == 1 and r.json()["price_cents"] == 0 for r in inquiries)
    base = "/offers/1"

    async def thread(client):
        return (await client.get("/api" + base + "/conversation")).json()

    assert (await post(buyer, base + "/messages", {"text": "可以调光吗？"})).status_code == 200
    assert (await post(seller, base + "/messages", {"text": "可以，三档亮度。"})).status_code == 200
    assert (await post(other, base + "/price", {"price_cents": 100, "version": 0})).status_code == 403
    assert (await post(seller, base + "/agree")).status_code == 409
    assert (await post(buyer, base + "/price", {"price_cents": 3800, "version": 0})).json()["state"] == 1
    assert (await post(buyer, base + "/agree", {"version": 1})).json()["trade_id"] == 0
    assert (await post(seller, base + "/price", {"price_cents": 3500, "version": 1})).status_code == 200
    page = await thread(buyer)
    assert page["version"] == 2 and not page["buyer_agreed"] and not page["seller_agreed"]
    assert [m["text"] for m in page["messages"]] == ["可以调光吗？", "可以，三档亮度。"]
    # The same numeric price can recur. Only the displayed version can be signed.
    for version, amount in [(2, 3800), (3, 3500)]:
        assert (await post(buyer, base + "/price", {"price_cents": amount, "version": version})).status_code == 200
    for stale in (0, 1, 2):
        assert (await post(seller, base + "/agree", {"version": stale})).status_code == 409
        assert (await post(buyer, base + "/price", {"price_cents": 100, "version": stale})).status_code == 409
    assert (await post(other, "/items/1/inquiry")).json()["state"] == 5
    assert (await post(seller, base + "/agree", {"version": 4})).json()["trade_id"] == 0
    assert (await post(buyer, base + "/price", {"price_cents": 3500, "version": 4})).status_code == 200
    assert (await thread(buyer))["seller_agreed"]
    accepted = await post(buyer, base + "/agree", {"version": 4})
    assert accepted.json()["trade_id"] == 1
    assert (await post(seller, base + "/price", {"price_cents": 900, "version": 4})).status_code == 409
    assert (await post(other, "/trades/1/cancel")).status_code == 403
    cancelled = await post(buyer, "/trades/1/cancel")
    assert cancelled.json()["state"] == 4
    assert (await post(seller, "/trades/1/cancel")).json()["state"] == 4
    assert (await thread(seller))["trade_state"] == 4
    assert (await post(buyer, "/trades/1/complete")).status_code == 409
    assert (await post(other, "/items/1/inquiry")).status_code == 409
    assert (await post(buyer, "/trades/1/relist")).status_code == 403
    assert (await post(seller, "/trades/1/relist")).json() == {"item_id": 1, "state": 1}
    assert (await post(seller, "/trades/1/relist")).status_code == 200
    market = (await other.get("/api/market")).json()
    assert market["items"][0]["images"] == [ref] and market["outgoing"][0]["state"] == 4
    new_offer = (await post(other, "/items/1/offers", {"price_cents": 3200})).json()["offer_id"]
    new_base = f"/offers/{new_offer}"
    await post(other, new_base + "/agree")
    assert (await post(seller, new_base + "/agree")).json()["trade_id"] == 2
    assert (await post(seller, "/trades/1/relist")).status_code == 409
    assert (await post(buyer, base + "/messages", {"text": "过期请求"})).status_code == 409
    assert (await post(other, "/trades/2/complete")).json()["state"] == 3
    assert (await post(seller, "/trades/2/cancel")).status_code == 409
    assert (await thread(seller))["trade_state"] == 4
    assert server.snapshot.read_bytes()[5] == 4

    # Start an independent C process with an exact copy of the persisted bytes.
    restored = tmp_path / "restored"
    restored.mkdir()
    (restored / server.snapshot.name).write_bytes(server.snapshot.read_bytes())
    with Server(ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"), restored) as second:
        peer = await Peer.connect("127.0.0.1", second.port, "user1", "test123")
        try:
            trades = await peer.records("trades")
            assert [(t["state"], t["price_cents"]) for t in trades] == [(4, 3500), (3, 3200)]
            raw = await peer.call(0x5A, struct.pack("!II", 1, 0))
            assert struct.unpack_from("!II", raw, 24) == (4, 4)
            assert len(raw) == 32 + 2 * 264
        finally:
            await peer.close()


@pytest.mark.asyncio
async def test_handoff_cancel_completion_race(env):
    _, _, (seller, buyer, _), _ = env
    await post(seller, "/items", {"title": "台灯", "price_cents": 3800})
    await post(buyer, "/items/1/offers", {"price_cents": 3500})
    await post(seller, "/offers/1/agree")
    await post(buyer, "/offers/1/agree")
    cancel, complete = await asyncio.gather(post(seller, "/trades/1/cancel"), post(buyer, "/trades/1/complete"))
    assert sorted([cancel.status_code, complete.status_code]) == [200, 409]
    market = (await buyer.get("/api/market")).json()
    assert market["trades"][0]["state"] == market["items"][0]["state"] == (4 if cancel.is_success else 3)


@pytest.mark.asyncio
async def test_local_signup_trade_and_restart(env, tmp_path):
    app, server, (seller, buyer, other), _ = env
    for client in (seller, buyer, other):
        await post(client, "/logout")
    name = "campus_lamp"
    secret = "campus-pass-19"
    form = {"username": name, "password": secret}
    assert (await post(other, "/register", {"username": "User1", "password": secret})).status_code == 409
    assert (await post(other, "/register", {"username": name, "password": "123"})).status_code == 422
    results = await asyncio.gather(post(seller, "/register", form), post(other, "/register", form))
    assert sorted(r.status_code for r in results) == [201, 409]
    if results[1].status_code == 201:
        seller, other = other, seller
    owner = (await seller.get("/api/me")).json()["user_id"]
    assert owner >= 22
    assert (await post(other, "/login", form)).status_code == 409  # one live session
    second = await post(buyer, "/register", {"username": "DeskBuyer", "password": "Desk-pass-28"})
    assert second.status_code == 201 and second.json()["user_id"] != owner
    await post(buyer, "/wishes", {"keywords": "台灯"})
    ref = await upload(seller)
    listed = await post(seller, "/items", {"title": "旧台灯", "price_cents": 4000, "images": [ref]})
    assert listed.json()["seller_id"] == owner
    assert len((await buyer.get("/api/market")).json()["notices"]) == 1
    assert (await post(buyer, "/items/1/inquiry")).json()["buyer_id"] == second.json()["user_id"]
    assert (await post(seller, "/offers/1/price", {"price_cents": 3500, "version": 0})).is_success
    for client in (buyer, seller):
        assert (await post(client, "/offers/1/agree", {"version": 1})).is_success
    assert (await post(buyer, "/trades/1/complete")).json()["state"] == 3
    await post(seller, "/logout")
    assert (await post(other, "/login", {"username": name, "password": "wrongpass"})).status_code != 200
    snapshot = server.snapshot.read_bytes()
    assert snapshot[5] == 5 and secret.encode() not in snapshot and b"Desk-pass-28" not in snapshot
    restored = tmp_path / "signup-restart"
    restored.mkdir()
    (restored / server.snapshot.name).write_bytes(snapshot)
    with Server(ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server"), restored) as second_server:
        peer = await Peer.connect("127.0.0.1", second_server.port, name, secret)
        assert peer.user_id == owner
        assert (await peer.records("trades"))[0]["price_cents"] == 3500
        await peer.close()
        cli = await asyncio.create_subprocess_exec(
            str(ROOT / os.getenv("MCM_TEST_CLIENT", "bin/mcm-client")), "127.0.0.1",
            str(second_server.port), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        output, _ = await asyncio.wait_for(cli.communicate(f"login\n{name}\n{secret}\ntrades seller\nquit\n".encode()), 6)
        assert cli.returncode == 0 and b"COMPLETED" in output and secret.encode() not in output


@pytest.mark.asyncio
async def test_cli_agrees_only_at_named_revised_price(env):
    _, server, (seller, buyer, _), _ = env
    await post(seller, "/items", {"title": "台灯", "price_cents": 4000})
    await post(buyer, "/items/1/offers", {"price_cents": 3800})
    await post(seller, "/offers/1/price", {"price_cents": 3500, "version": 0})
    await post(seller, "/offers/1/agree", {"version": 1})
    await post(buyer, "/logout")
    cli = await asyncio.create_subprocess_exec(
        str(ROOT / os.getenv("MCM_TEST_CLIENT", "bin/mcm-client")), "127.0.0.1", str(server.port),
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
    output, _ = await asyncio.wait_for(cli.communicate(
        b"login\nuser2\ntest123\nagree 1 38.00\nagree 1 35.00\nconfirm 1\nquit\n"), 6)
    assert cli.returncode == 0 and b"check the current offer price" in output
    assert output.count(b"AGREE_OK") == 1 and b"COMPLETED" in output


@pytest.mark.asyncio
async def test_signup_migrates_existing_chat_and_supports_larger_user_ids(env):
    _, server, (seller, buyer, newcomer), _ = env
    await post(seller, "/items", {"title": "台灯", "price_cents": 4000})
    await post(buyer, "/items/1/offers", {"price_cents": 3800})
    await post(buyer, "/offers/1/messages", {"text": "旧对话"})
    old = server.snapshot.read_bytes()
    assert old[5] == 3
    await post(newcomer, "/logout")
    # Exercise the boundary of the buyer bitset.
    for i in range(12):
        signup = await post(newcomer, "/register", {"username": f"desk{i}", "password": "local-lamp-19"})
        assert signup.status_code == 201
        if i < 11:
            await post(newcomer, "/logout")
    assert signup.json()["user_id"] == 33
    assert Path(str(server.snapshot) + ".v3.bak").read_bytes() == old
    thread = (await buyer.get("/api/offers/1/conversation")).json()
    assert thread["version"] == 0 and thread["messages"][0]["text"] == "旧对话"
    assert (await post(newcomer, "/items/1/offers", {"price_cents": 3500})).json()["buyer_id"] == 33
    await post(seller, "/offers/2/agree")
    assert (await post(newcomer, "/offers/2/agree")).json()["trade_id"] == 1


@pytest.mark.asyncio
async def test_twenty_buyers_current_agreement_and_replay(env):
    """Twenty real C-backed buyers race on same-price consent, not accept."""
    app, _, (seller, buyer, rival), _ = env
    async with AsyncExitStack() as stack:
        buyers = [buyer, rival]
        for index in range(18):
            client = await stack.enter_async_context(httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://testserver", headers={"x-mcm-client": "web"}))
            registered = await post(client, "/register", {
                "username": f"race_buyer_{index}", "password": "race-test-2026"})
            assert registered.status_code == 201, registered.text
            buyers.append(client)
        item = await post(seller, "/items", {
            "title": "并发交易验证台灯", "price_cents": 4000, "images": []})
        assert item.status_code == 200, item.text
        item_id = item.json()["item_id"]
        gate = asyncio.Event()

        async def offer(client):
            await gate.wait()
            return await post(client, f"/items/{item_id}/offers", {"price_cents": 3800})

        tasks = [asyncio.create_task(offer(client)) for client in buyers]
        gate.set()
        offers = await asyncio.wait_for(asyncio.gather(*tasks), 20)
        assert all(r.status_code == 200 for r in offers), [r.text for r in offers]
        offer_ids = [r.json()["offer_id"] for r in offers]
        assert len(set(offer_ids)) == 20
        market = (await seller.get("/api/market")).json()
        assert len(market["incoming"]) == 20 and not market["trades"]
        assert all(o["state"] == 1 for o in market["incoming"])
        print("CURRENT20: 20 distinct pending offers; 0 trades")

        versions = []
        for oid in offer_ids:
            conversation = await seller.get(f"/api/offers/{oid}/conversation")
            assert conversation.status_code == 200, conversation.text
            versions.append(conversation.json()["version"])
            response = await post(seller, f"/offers/{oid}/agree", {"version": versions[-1]})
            assert response.status_code == 200 and response.json()["trade_id"] == 0, response.text
        assert not (await seller.get("/api/market")).json()["trades"]
        gate = asyncio.Event()
        keys = [str(uuid.uuid4()) for _ in buyers]

        async def agree(index):
            await gate.wait()
            return await post(buyers[index], f"/offers/{offer_ids[index]}/agree",
                              {"version": versions[index]}, keys[index])

        tasks = [asyncio.create_task(agree(i)) for i in range(20)]
        gate.set()
        results = await asyncio.wait_for(asyncio.gather(*tasks), 20)
        assert sorted(r.status_code for r in results) == [200] + [409] * 19, [r.text for r in results]
        winner = next(i for i, r in enumerate(results) if r.status_code == 200)
        trade_id = results[winner].json()["trade_id"]
        market = (await seller.get("/api/market")).json()
        assert len(market["trades"]) == 1 and market["trades"][0]["trade_id"] == trade_id
        assert market["trades"][0]["state"] == 2
        assert sum(o["state"] == 2 for o in market["incoming"]) == 1
        assert sum(o["state"] == 4 for o in market["incoming"]) == 19
        print("CURRENT20: same-price consents -> 1 reserved trade; 19 competing offers invalidated")
        replay = await post(buyers[winner], f"/offers/{offer_ids[winner]}/agree",
                            {"version": versions[winner]}, keys[winner])
        assert replay.status_code == 200 and replay.json() == results[winner].json()
        assert len((await seller.get("/api/market")).json()["trades"]) == 1
        print(f"CURRENT20: repeated operation returns identical trade_id={trade_id}; total trades=1")
        assert (await post(seller, f"/trades/{trade_id}/complete")).status_code == 403
        for _ in range(2):
            completed = await post(buyers[winner], f"/trades/{trade_id}/complete")
            assert completed.status_code == 200 and completed.json()["state"] == 3
        final = (await seller.get("/api/market")).json()
        assert len(final["trades"]) == 1 and final["trades"][0]["state"] == 3
        print("CURRENT20: seller completion rejected; buyer completion and repeat stable")
