"""Campus gateway contracts exercised through HTTP, backed by an isolated real C server."""

import asyncio
import json
import math
import os
import sqlite3
import subprocess
import time
import uuid
from contextlib import AsyncExitStack, asynccontextmanager, closing
from pathlib import Path

import httpx
import pytest

from gateway.app import create_app
from gateway.identity import StudentIdentity
from gateway.protocol import MarketError, Peer
from transaction_support import Server

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / os.getenv("MCM_TEST_SERVER", "bin/mcm-server")
LOOPBACK = ("--bind-host", "127.0.0.1")
pytestmark = pytest.mark.asyncio


def success(response):
    assert response.is_success, (
        response.request.url.path,
        response.status_code,
        response.text,
    )
    return response.json()


async def post(client, path, payload=None, key=None):
    # Materialize the listing factory's sample photo; explicit empty lists still reach the server.
    rows = [payload] if path == "/items" else (payload or {}).get("items", []) if path == "/move-batches" else []
    for row in rows:
        if row.get("images") == ["fixture:book"]:
            photo = (ROOT / "tests/enhanced/fixtures/book.jpg").read_bytes()
            ref = success(await client.post("/api/images", files={"file": ("book.jpg", photo, "image/jpeg")}))["ref"]
            row["images"] = [ref]
    return await client.post(
        "/api" + path,
        json=payload or {},
        headers={
            "x-operation-id": key or str(uuid.uuid4()),
        },
    )


class Campus:
    def __init__(self, directory):
        self.directory = directory
        self.database = directory / "campus.sqlite3"
        self.mail = {}
        self.case_mail = []
        self.offset = 0

    def deliver(self, email, code, purpose):
        self.mail[email, purpose] = code

    @asynccontextmanager
    async def run(self, *, course_mode=False, session_limit=None):
        args = LOOPBACK if course_mode else (*LOOPBACK, "--database", self.database)
        with Server(SERVER, self.directory, extra_args=args) as server:
            self.server = server
            identity = StudentIdentity(
                self.database,
                deliver=self.deliver,
                clock=lambda: time.time() + self.offset,
            )
            self.identity = identity
            self.app = create_app(
                port=server.port,
                media_root=self.directory / "media",
                identity=identity,
                case_mail_delivery=self.case_mail.append,
                course_mode=course_mode,
                **({"session_limit": session_limit} if session_limit is not None else {}),
            )
            async with (
                self.app.router.lifespan_context(self.app),
                AsyncExitStack() as self.stack,
            ):
                yield self

    async def client(self):
        return await self.stack.enter_async_context(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://testserver",
                headers={"x-mcm-client": "web"},
            )
        )

    async def challenge(self, client, name, purpose):
        email = f"test.{name}@student.must.edu.mo"
        result = success(
            await post(
                client,
                "/auth/challenges",
                {
                    "email": email,
                    "username": name,
                    "purpose": purpose,
                },
            )
        )
        return {**result, "purpose": purpose, "code": self.mail.pop((email.lower(), purpose)),
                **({"password": f"Campus-{name}-2026"} if purpose == "register" else {})}

    async def sign_in(self, name, purpose="register", *, legacy_password=None):
        client = await self.client()
        if purpose == "bind":
            # Exercise historical imports offline. No public binding route remains.
            email = f"test.{name}@student.must.edu.mo"
            proof = self.identity.issue(email, name, "bind", "fixture")
            self.identity.verify(proof["challenge_id"], self.mail.pop((email, "bind")), "bind", legacy_password)
            self.offset += 61
            purpose = "login"
        challenge = await self.challenge(client, name, purpose)
        response = await post(client, "/auth/verify", challenge)
        if response.status_code == 403 and response.json().get("detail") == "请通过管理员入口登录":
            response = await post(client, "/auth/verify", await self.challenge(client, name, "staff"))
        user = success(response)
        assert user["username"] == name
        return client


def listing(city="macau", title="教材", price=4000):
    return {
        "city": city,
        "title": title,
        "price_cents": price,
        "description": "封面有折痕",
        "images": ["fixture:book"],
    }


async def catalog(client, city="all", scope="available", limit=8, **filters):
    before = 0
    rows = []
    while True:
        result = success(
            await client.get(
                "/api/catalog",
                params={
                    "city": city,
                    "scope": scope,
                    "before": before,
                    "limit": limit,
                    **filters,
                },
            )
        )
        page = result["items"]
        assert len(page) <= limit
        rows.extend(page)
        cursor = result["next_before"]
        if not cursor:
            break
        assert page and cursor == page[-1]["item_id"]
        assert not before or cursor < before
        before = cursor
    ids = [x["item_id"] for x in rows]
    assert ids == sorted(set(ids), reverse=True)
    return rows


async def inquiry(seller, buyer):
    item = success(await post(seller, "/items", listing()))
    offer = success(await post(buyer, f"/items/{item['item_id']}/inquiry"))
    return f"/offers/{offer['offer_id']}"


async def test_last_session_reserved_while_connecting_and_released_on_error_or_cancel(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    async with env.run():
        # Register all accounts through OTP before creating the fixed 23-session baseline.
        contenders = []
        for name in ("last_one", "last_two", "retry_one", "retry_two"):
            c = await env.sign_in(name)
            success(await post(c, "/logout"))
            contenders.append((name, c))
        env.offset += 61
        logins = [(c, await env.challenge(c, name, "login")) for name, c in contenders]
        standing = [await env.sign_in(f"seat{i}") for i in range(23)]
        original = Peer.connect
        entered = asyncio.Event()
        release = asyncio.Event()
        failure = False

        async def hold(*args, **kwargs):
            entered.set()
            await release.wait()
            if failure:
                raise OSError("synthetic connection failure")
            return await original(*args, **kwargs)

        monkeypatch.setattr(Peer, "connect", staticmethod(hold))

        async def verify(index):
            c, fields = logins[index]
            return await post(c, "/auth/verify", fields)

        task = asyncio.create_task(verify(0))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            assert (await verify(1)).status_code == 429
            release.set()
            success(await task)
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
        assert len(env.app.state.sessions) == 24
        assert all(
            r.is_success
            for r in await asyncio.gather(*(c.get("/api/catalog") for c in standing))
        )
        success(await post(logins[0][0], "/logout"))

        failure = True
        assert (await verify(1)).status_code == 503
        failure = False
        entered.clear()
        release.clear()
        task = asyncio.create_task(verify(2))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            release.set()
            await asyncio.gather(task, return_exceptions=True)
        success(await verify(3))
        assert len(env.app.state.sessions) == 24


@pytest.mark.parametrize("kind", (0x5A, 0x5B, 0x5C, 0x62, 0x63, 0x64, 0x65, 0x61, 0x90, 0x91))
async def test_interrupted_exchange_classifies_read_or_unconfirmed_write(kind):
    # The transport fails after receiving the complete request. A read can safely refresh.
    async def disconnect(reader, writer):
        try:
            await reader.readexactly(16)
        finally:
            writer.close()
            await writer.wait_closed()

    async with await asyncio.start_server(disconnect, "127.0.0.1", 0) as listener:
        reader, writer = await asyncio.open_connection(
            "127.0.0.1", listener.sockets[0].getsockname()[1]
        )
        peer = Peer(reader, writer)
        with pytest.raises(MarketError) as error:
            await peer.call(kind)
        assert error.value.uncertain is (kind in (0x61, 0x90))
        assert peer.closed


async def test_catalog_is_city_filtered_pageable_and_separate_from_private_queries(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    with Server(SERVER, tmp_path, extra_args=LOOPBACK) as old:
        legacy = old.peer("user1").post(title="旧课本")
        snapshot = old.snapshot.read_bytes()
    async with env.run():
        seller = await env.sign_in("desk")
        buyer = await env.sign_in("lamp")
        own, macau, zhuhai = [], [], []
        for index in range(8):
            city = "macau" if index % 2 else "zhuhai"
            client = seller if index % 3 else buyer
            item = success(
                await post(
                    client, "/items", listing(city, f"教材 {index}", 1500 + 100 * index)
                )
            )
            (macau if index % 2 else zhuhai).append(item["item_id"])
            if client is seller:
                own.append(item["item_id"])
        for data in (
            {k: v for k, v in listing().items() if k != "city"},
            {**listing(), "city": "unknown"},
        ):
            assert (await post(seller, "/items", data)).status_code == 422
        calls = []
        original = Peer.call

        async def trace(self, kind, payload=b""):
            calls.append(kind)
            return await original(self, kind, payload)

        monkeypatch.setattr(Peer, "call", trace)
        for city, expected in (("macau", macau), ("zhuhai", zhuhai)):
            rows = await catalog(buyer, city, limit=2)
            assert [row["item_id"] for row in rows] == expected[::-1]
            assert all(row["city"] == city for row in rows)
        assert [
            r["item_id"] for r in await catalog(seller, scope="mine", limit=2)
        ] == own[::-1]
        assert [
            r["item_id"]
            for r in await catalog(buyer, "zhuhai", limit=1, q="教材", max_price=1700)
        ] == zhuhai[1::-1]
        rows = await catalog(buyer, limit=3)
        assert [r["item_id"] for r in rows] == sorted(
            [*macau, *zhuhai, legacy.item_id], reverse=True
        )
        assert rows[-1]["city"] == "unspecified" and rows[-1]["title"] == "旧课本"
        assert set(calls) == {0x62}
    assert old.snapshot.read_bytes() == snapshot
    env.offset += 61
    async with env.run():
        seller = await env.sign_in("desk", "login")
        assert await catalog(seller, limit=2) == rows


async def test_lost_publication_reply_reconciles_after_restart_without_duplicate_notice(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    key = str(uuid.uuid4())
    async with env.run():
        seller = await env.sign_in("seller")
        buyer = await env.sign_in("buyer")
        success(await post(buyer, "/wishes", {"keywords": "教材", "max_price": 5000}))
        with (ROOT / "tests/enhanced/fixtures/book.jpg").open("rb") as image:
            ref = success(
                await seller.post(
                    "/api/images", files={"file": ("book.jpg", image, "image/jpeg")}
                )
            )["ref"]
        payload = {**listing(), "images": [ref]}
        peer = next(
            s.peer for s in env.app.state.sessions.values() if s.username == "seller"
        )
        read = peer.reader.readexactly

        async def lose_reply_after_commit(count):
            data = await read(count)
            if count != 16:
                raise asyncio.IncompleteReadError(b"", count)
            return data

        monkeypatch.setattr(peer.reader, "readexactly", lose_reply_after_commit)
        lost = await post(seller, "/items", payload, key)
        assert lost.status_code == 503 and lost.json()["uncertain"] is True
    env.offset += 61
    async with env.run():
        seller = await env.sign_in("seller", "login")
        buyer = await env.sign_in("buyer", "login")
        receipt_path = "/api/publications/" + key
        assert (await buyer.get(receipt_path)).status_code in (403, 404)
        receipt = success(await seller.get(receipt_path))
        for name, value in payload.items():
            assert receipt[name] == value
        replay = success(await post(seller, "/items", payload, key))
        assert receipt == replay
        # A fresh session bypasses the gateway's per-session operation cache.
        success(await post(seller, "/logout"))
        env.offset += 61
        seller = await env.sign_in("seller", "login")
        assert (
            await post(seller, "/items", {**payload, "city": "zhuhai"}, key)
        ).status_code == 409
        assert [r["item_id"] for r in await catalog(buyer)] == [receipt["item_id"]]
        notices = success(await buyer.get("/api/inbox"))["notices"]
        assert len(notices) == 1 and notices[0]["item_id"] == receipt["item_id"]


async def test_completed_trade_keeps_private_conversation_and_agreed_terms(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        seller = await env.sign_in("seller")
        buyer = await env.sign_in("buyer")
        guest = await env.sign_in("guest")
        with (ROOT / "tests/enhanced/fixtures/mug.jpg").open("rb") as image:
            ref = success(
                await seller.post(
                    "/api/images", files={"file": ("mug.jpg", image, "image/jpeg")}
                )
            )["ref"]
        payload = {**listing("zhuhai"), "images": [ref]}
        item = success(await post(seller, "/items", payload))
        iid = item["item_id"]
        offer = success(await post(buyer, f"/items/{iid}/inquiry"))
        oid = offer["offer_id"]
        thread = f"/offers/{oid}"
        success(await post(buyer, thread + "/messages", {"text": "能否在珠海交收？"}))
        success(
            await post(seller, thread + "/messages", {"text": "可以，报价四十元。"})
        )
        success(
            await post(seller, thread + "/price", {"price_cents": 4000, "version": 0})
        )
        success(
            await post(buyer, thread + "/price", {"price_cents": 3800, "version": 1})
        )
        assert (
            await post(seller, thread + "/agree", {"version": 1})
        ).status_code == 409
        assert (
            success(await post(buyer, thread + "/agree", {"version": 2}))["trade_id"]
            == 0
        )
        tid = success(await post(seller, thread + "/agree", {"version": 2}))["trade_id"]
        terms_path = f"/api/trades/{tid}/terms"
        terms = success(await buyer.get(terms_path))
        assert terms["conversation_id"] == oid and terms["price_cents"] == 3800
        assert terms["item"]["item_id"] == iid
        for field, value in payload.items():
            assert terms["item"][field] == value
        assert success(await seller.get(terms_path)) == terms
        assert (await guest.get(terms_path)).status_code in (403, 404)
        assert (await guest.get("/api" + thread + "/conversation")).status_code in (
            403,
            404,
        )
        assert (
            await post(guest, thread + "/messages", {"text": "第三方"})
        ).status_code in (403, 404)
        assert success(await post(buyer, f"/trades/{tid}/complete"))["state"] == 3
        assert (
            await post(seller, thread + "/price", {"price_cents": 5000, "version": 2})
        ).status_code == 409
        assert await catalog(buyer, "zhuhai") == []
        mine = await catalog(seller, "zhuhai", scope="mine")
        assert len(mine) == 1 and mine[0]["state"] == 3
    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        seller = await env.sign_in("seller", "login")
        assert success(await buyer.get(terms_path)) == terms
        success(await post(seller, thread + "/messages", {"text": "已交收，谢谢。"}))
        success(await post(buyer, thread + "/messages", {"text": "收到。"}))
        conversation = success(await buyer.get("/api" + thread + "/conversation"))
        assert (
            success(await seller.get("/api" + thread + "/conversation")) == conversation
        )
        assert [m["text"] for m in conversation["messages"]] == [
            "能否在珠海交收？",
            "可以，报价四十元。",
            "已交收，谢谢。",
            "收到。",
        ]
        assert conversation["trade_state"] == 3 and conversation["price_cents"] == 3800
        assert success(await seller.get(terms_path)) == terms
        trades = success(await seller.get("/api/exchanges"))["trades"]
        assert [(t["trade_id"], t["state"], t["price_cents"]) for t in trades] == [
            (tid, 3, 3800)
        ]


async def test_messages_exceed_snapshot_capacity_keep_order_and_roll_back_on_storage_failure(
    tmp_path,
):
    env = Campus(tmp_path)
    total = 2049
    async with env.run():
        seller = await env.sign_in("seller")
        buyer = await env.sign_in("buyer")
        thread = await inquiry(seller, buyer)
        path = thread + "/messages"
        ids = []
        for index in range(total):
            # A two-party transcript exceeds the old snapshot capacity without
            # using the intentionally rate-limited unilateral spam pattern.
            sender = buyer if index % 2 == 0 else seller
            sent = success(await post(sender, path, {"text": f"交收记录 {index}"}))
            ids.append(sent["id"])
        assert ids == sorted(set(ids))
        # A real SQLite failure on the next insert, isolated to this temporary database.
        with closing(sqlite3.connect(env.database)) as db, db:
            db.execute(
                "CREATE TRIGGER test_no_space BEFORE INSERT ON message "
                "BEGIN SELECT RAISE(ABORT, 'test storage error'); END"
            )
        failed = await post(seller, path, {"text": "保存失败"})
        assert failed.status_code >= 400
        tail = success(
            await buyer.get(
                "/api" + thread + "/conversation", params={"after": ids[-1]}
            )
        )
        assert tail["messages"] == [] and not tail["more"]
        with closing(sqlite3.connect(env.database)) as db, db:
            db.execute("DROP TRIGGER test_no_space")
        recovered = success(await post(seller, path, {"text": "恢复写入"}))
    env.offset += 61
    async with env.run():
        seller = await env.sign_in("seller", "login")
        after, messages = 0, []
        while True:
            page = success(
                await seller.get(
                    "/api" + thread + "/conversation", params={"after": after}
                )
            )
            messages.extend(page["messages"])
            if not page["more"]:
                break
            assert page["messages"] and page["messages"][-1]["id"] > after
            after = page["messages"][-1]["id"]
        assert [m["id"] for m in messages] == ids + [recovered["id"]]
        assert [m["text"] for m in messages] == [
            f"交收记录 {n}" for n in range(total)
        ] + ["恢复写入"]


@pytest.mark.parametrize("count", (4, 12, 24))
async def test_mixed_workload_on_distinct_verified_clients(tmp_path, count):
    """All clients start together and run the same read, write and retry loop."""
    env = Campus(tmp_path)
    rounds = 6
    async with env.run():
        clients = [await env.sign_in(f"member{i}") for i in range(count)]
        seller, buyer = clients[:2]
        # Keep chat threads independent of the item traded during the run. Completing a
        # trade legitimately invalidates all competing offers on that particular item.
        desk = success(await post(seller, "/items", listing()))
        threads = []
        for client in clients[1:]:
            offer = success(await post(client, f"/items/{desk['item_id']}/inquiry"))
            threads.append(f"/offers/{offer['offer_id']}")
        threads.insert(
            0, threads[0]
        )  # Both participants of the first thread are active.
        trade_item = success(
            await post(seller, "/items", listing("zhuhai", "交易商品"))
        )
        offer = success(
            await post(
                buyer, f"/items/{trade_item['item_id']}/offers", {"price_cents": 3800}
            )
        )
        agree = f"/offers/{offer['offer_id']}/agree"
        success(await post(seller, agree, {"version": 0}))

        gate = asyncio.Barrier(count)
        samples = []
        tid = None

        async def measured(operation, request):
            start = time.perf_counter()
            response = await request
            samples.append(
                (operation, (time.perf_counter() - start) * 1000, response.status_code)
            )
            return success(response)

        async def worker(index):
            nonlocal tid
            client, thread = clients[index], threads[index]
            await gate.wait()
            for iteration in range(rounds):
                page = await measured(
                    "catalog",
                    client.get("/api/catalog", params={"city": "macau", "limit": 2}),
                )
                assert [row["item_id"] for row in page["items"]] == [desk["item_id"]]
                await measured(
                    "conversation", client.get("/api" + thread + "/conversation")
                )
                key = str(uuid.uuid4())
                message = {"text": f"本机压力测试 {index}/{iteration}"}
                saved = await measured(
                    "message", post(client, thread + "/messages", message, key)
                )
                retry = await measured(
                    "retry", post(client, thread + "/messages", message, key)
                )
                assert retry == saved
                if index == 1 and iteration == 0:
                    tid = (
                        await measured("agree", post(client, agree, {"version": 0}))
                    )["trade_id"]
                if index == 1 and iteration == rounds - 1:
                    result = await measured(
                        "complete", post(client, f"/trades/{tid}/complete")
                    )
                    assert result["state"] == 3

        await asyncio.wait_for(
            asyncio.gather(*(worker(i) for i in range(count))), timeout=60
        )
        assert len(samples) == count * rounds * 4 + 2
        trades = success(await seller.get("/api/exchanges"))["trades"]
        assert [(t["trade_id"], t["state"]) for t in trades] == [(tid, 3)]
        for index in range(1, count):
            rows = success(
                await clients[index].get("/api" + threads[index] + "/conversation")
            )["messages"]
            assert len(rows) == rounds * (2 if index == 1 else 1)
        elapsed = sorted(ms for _, ms, _ in samples)
        # Nearest rank; registration, setup, and post-run invariant checks are excluded.
        latencies = {
            f"p{p}_ms": round(elapsed[math.ceil(len(elapsed) * p / 100) - 1], 2)
            for p in (50, 95, 99)
        }
        print(
            "CAMPUS_MIXED",
            json.dumps(
                {
                    "clients": count,
                    "requests": len(samples),
                    "successful": sum(200 <= status < 300 for _, _, status in samples),
                    **latencies,
                },
                sort_keys=True,
            ),
        )


async def test_v5_completed_order_and_message_nonce_survive_binding_and_restart(
    tmp_path,
):
    env = Campus(tmp_path)
    snapshot = tmp_path / "market.snapshot"
    credentials = (("oldbooks", "desk-lamp-06"), ("oldreader", "cup-saucer-91"))
    old_ids = []
    message = {"text": "图书馆门口交收。"}
    key = "legacy-message-2026-01"

    async with env.run(course_mode=True):
        clients = []
        for name, password in credentials:
            client = await env.client()
            account = success(
                await post(
                    client, "/register", {"username": name, "password": password}
                )
            )
            clients.append(client)
            old_ids.append(account["user_id"])
        seller, buyer = clients
        with (ROOT / "tests/enhanced/fixtures/book.jpg").open("rb") as image:
            ref = success(
                await seller.post(
                    "/api/images", files={"file": ("book.jpg", image, "image/jpeg")}
                )
            )["ref"]
        item = {
            "title": "旧版教材",
            "description": "封面留有签名",
            "price_cents": 4000,
            "images": [ref],
        }
        iid = success(await post(seller, "/items", item))["item_id"]
        offer = success(
            await post(buyer, f"/items/{iid}/offers", {"price_cents": 3800})
        )
        thread = f"/offers/{offer['offer_id']}"
        sent = success(await post(buyer, thread + "/messages", message, key))
        assert sent["id"] > 0
        success(await post(seller, thread + "/agree"))
        tid = success(await post(buyer, thread + "/agree"))["trade_id"]
        assert success(await post(buyer, f"/trades/{tid}/complete"))["state"] == 3
        original_messages = success(
            await seller.get("/api" + thread + "/conversation")
        )["messages"]
        assert original_messages == [
            {"id": sent["id"], "sender_id": old_ids[1], **message}
        ]
    original_snapshot = snapshot.read_bytes()
    assert original_snapshot[5] == 5
    assert old_ids[0] != old_ids[1]

    for purpose in ("bind", "login"):
        async with env.run():
            clients = []
            for (name, password), old_uid in zip(credentials, old_ids, strict=True):
                client = await env.sign_in(
                    name,
                    purpose,
                    legacy_password=password if purpose == "bind" else None,
                )
                assert success(await client.get("/api/me"))["user_id"] == old_uid
                clients.append(client)
            seller, buyer = clients
            [own] = await catalog(seller, scope="mine")
            assert (
                own["item_id"],
                own["seller_id"],
                own["price_cents"],
                own["city"],
                own["state"],
            ) == (iid, old_ids[0], 4000, "unspecified", 3)
            for client in clients:
                [order] = success(await client.get("/api/exchanges"))["trades"]
                assert (order["trade_id"], order["state"], order["price_cents"]) == (
                    tid,
                    3,
                    3800,
                )
                terms = success(await client.get(f"/api/trades/{tid}/terms"))
                assert (
                    terms["price_cents"] == 3800
                    and terms["conversation_id"] == offer["offer_id"]
                )
                assert terms["item"]["item_id"] == iid
                assert {k: terms["item"][k] for k in item} == item
                assert (
                    success(await client.get("/api" + thread + "/conversation"))[
                        "messages"
                    ]
                    == original_messages
                )
            # This is each gateway's first send: only the nonce imported from v5 can deduplicate it.
            assert (
                success(await post(buyer, thread + "/messages", message, key)) == sent
            )
            assert (
                success(await seller.get("/api" + thread + "/conversation"))["messages"]
                == original_messages
            )
        assert snapshot.read_bytes() == original_snapshot
        env.offset += 61


async def test_occupied_port_cannot_commit_stale_import_before_final_cutover(tmp_path):
    env = Campus(tmp_path)
    with Server(SERVER, tmp_path, extra_args=LOOPBACK) as old:
        seller = old.peer("user1")
        first = seller.post(title="切换前的课本")
        failed = subprocess.run(
            [
                SERVER,
                str(old.port),
                *LOOPBACK,
                "--no-udp",
                "--snapshot",
                old.snapshot,
                "--database",
                env.database,
            ],
            capture_output=True,
            text=True,
            timeout=5,
            cwd=tmp_path,
        )
        assert failed.returncode != 0 and "listen" in failed.stderr.lower(), (
            failed.stderr
        )
        committed = False
        if env.database.exists():
            with closing(
                sqlite3.connect(env.database.as_uri() + "?mode=ro", uri=True)
            ) as db:
                if db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='core'"
                ).fetchone():
                    committed = (
                        db.execute("SELECT 1 FROM core LIMIT 1").fetchone() is not None
                    )
        latest = seller.post(title="旧服务继续发布的课本")
        final_snapshot = old.snapshot.read_bytes()
    async with env.run():
        observer = await env.sign_in("observer")
        records = [(row["item_id"], row["title"]) for row in await catalog(observer)]
        assert (committed, records) == (
            False,
            [(latest.item_id, latest.title), (first.item_id, first.title)],
        )
    assert old.snapshot.read_bytes() == final_snapshot
