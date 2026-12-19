"""BB-13–16 across the HTTP gateway, real TCP service and SQLite restart."""

import sqlite3

import pytest

from test_web import upload
from transaction_support import Server
from test_campus_architecture import (
    Campus,
    SERVER,
    LOOPBACK,
    catalog,
    listing,
    post,
    success,
)

pytestmark = pytest.mark.asyncio


def pricing(item):
    return item["pricing_mode"], item["price_cents"], item["price_max_cents"]


@pytest.mark.parametrize(
    "mode,low,high,canonical_high,budgets",
    [
        ("fixed", 4000, None, None, {3900: False, 4000: True}),
        ("expected", 4000, None, None, {3900: False, 4000: True}),
        ("expected", 3500, 4500, 4500, {3400: False, 3500: True, 4000: True}),
        ("expected", 4000, 4000, None, {3900: False, 4000: True}),
        ("unpriced", None, None, None, {4000: False}),
    ],
)
async def test_publication_budget_restart_and_first_proposal(
    tmp_path, mode, low, high, canonical_high, budgets
):
    env = Campus(tmp_path)
    expected = mode, low, canonical_high
    body = dict(listing(price=low), pricing_mode=mode, price_max_cents=high)
    for purpose in ("register", "login"):
        async with env.run():
            seller = await env.sign_in("seller", purpose)
            buyer = await env.sign_in("buyer", purpose)
            if purpose == "login":
                # Read the durable record before any retry can recreate it.
                assert pricing(success(await buyer.get("/api/items/1"))) == expected
                assert (
                    pricing(success(await seller.get("/api/publications/publish")))
                    == expected
                )
            assert (
                pricing(success(await post(seller, "/items", body, "publish")))
                == expected
            )
            assert (
                pricing(success(await seller.get("/api/publications/publish")))
                == expected
            )
            if high == 4500:
                assert (
                    await post(
                        seller, "/items", {**body, "price_max_cents": 4600}, "publish"
                    )
                ).status_code == 409
            assert pricing(success(await buyer.get("/api/items/1"))) == expected
            assert [pricing(row) for row in await catalog(buyer)] == [expected]
            for budget, present in budgets.items():
                rows = await catalog(buyer, max_price=budget)
                assert [pricing(row) for row in rows] == ([expected] if present else [])
            if low is None:
                assert [
                    pricing(row)
                    for row in await catalog(
                        buyer, max_price=4000, include_unpriced=True
                    )
                ] == [expected]
            with sqlite3.connect(env.database) as db:
                assert db.execute("SELECT price FROM catalog").fetchall() == [(low,)]
            if purpose == "login":
                success(await post(buyer, "/items/1/inquiry"))
                state = success(await buyer.get("/api/offers/1/conversation"))
                assert (
                    state["version"],
                    state["price_cents"],
                    state["buyer_agreed"],
                    state["seller_agreed"],
                ) == (0, 0, False, False)
                if mode != "fixed":
                    assert (
                        await post(buyer, "/offers/1/agree-listed", {"version": 0})
                    ).status_code == 409
                proposer = seller if low is None else buyer
                proposed = 4000 if mode == "expected" and high is None else 3800
                success(
                    await post(
                        proposer,
                        "/offers/1/price",
                        {"version": 0, "price_cents": proposed},
                    )
                )
                state = success(await buyer.get("/api/offers/1/conversation"))
                assert not state["buyer_agreed"] and not state["seller_agreed"]
                for party in (seller, buyer):
                    success(await post(party, "/offers/1/agree", {"version": 1}))
                terms = success(await buyer.get("/api/trades/1/terms"))
                assert (
                    pricing(terms["item"]) == expected
                    and terms["price_cents"] == proposed
                )
        env.offset += 61


async def test_inverted_range(tmp_path):
    async with Campus(tmp_path).run() as env:
        seller = await env.sign_in("seller")
        result = await post(
            seller,
            "/items",
            dict(listing(price=4500), pricing_mode="expected", price_max_cents=3500),
        )
        assert (
            result.status_code == 422
            and "下限" in result.text
            and "上限" in result.text
        )
        assert not await catalog(seller)


async def test_old_snapshot_price(tmp_path):
    with Server(SERVER, tmp_path, extra_args=LOOPBACK) as old:
        old.peer("user1").post(title="旧教材", price=4000)
    async with Campus(tmp_path).run() as env:
        buyer = await env.sign_in("buyer")
        assert pricing((await catalog(buyer, max_price=4000))[0]) == (
            "fixed",
            4000,
            None,
        )
        assert not await catalog(buyer, max_price=3999)


@pytest.mark.parametrize("change", [False, True])
async def test_message_reentry_and_versioned_reservation(tmp_path, change):
    async with Campus(tmp_path).run() as env:
        seller = await env.sign_in("seller")
        buyer = await env.sign_in("buyer")
        success(await post(seller, "/items", listing()))
        first = success(await post(buyer, "/items/1/inquiry"))
        base = "/offers/1"

        async def state():
            return success(await buyer.get("/api" + base + "/conversation"))

        success(await post(buyer, base + "/messages", {"text": "38 可以吗"}))
        assert success(await post(buyer, "/items/1/inquiry")) == first
        thread = await state()
        assert [m["text"] for m in thread["messages"]] == ["38 可以吗"]
        assert (
            thread["price_cents"],
            thread["item_state"],
            thread["trade_id"],
            thread["version"],
        ) == (0, 1, 0, 0)
        assert not thread["buyer_agreed"] and not thread["seller_agreed"]
        success(await post(buyer, base + "/agree-listed", {"version": 0}))
        thread = await state()
        assert (
            thread["price_cents"],
            thread["version"],
            thread["item_state"],
            thread["buyer_agreed"],
            thread["seller_agreed"],
        ) == (4000, 1, 1, True, False)
        if change:
            success(
                await post(seller, base + "/price", {"price_cents": 3800, "version": 1})
            )
            assert (
                await post(seller, base + "/agree", {"version": 1})
            ).status_code == 409
            thread = await state()
            assert not thread["seller_agreed"] and not thread["buyer_agreed"]
            success(await post(buyer, base + "/agree", {"version": 2}))
        for _ in range(2):
            success(
                await post(seller, base + "/agree", {"version": 2 if change else 1})
            )
        trades = success(await buyer.get("/api/exchanges"))["trades"]
        assert [(t["price_cents"], t["state"]) for t in trades] == [
            (3800 if change else 4000, 2)
        ]
        assert success(await buyer.get("/api/items/1"))["price_cents"] == 4000


async def test_native_inverted_range_and_receipt_rollback(tmp_path):
    """Exercise C validation independently of the HTTP publication model."""
    import struct
    from gateway.protocol import MarketError, field

    async with Campus(tmp_path).run() as env:
        seller = await env.sign_in("seller")
        peer = env.app.state.sessions[seller.cookies["mcm_session"]].peer
        key = b"range-check-test"
        prefix = key + bytes([1]) + field("教材", 64) + field("", 256)

        media = bytes([1]) + field(await upload(seller),33) + bytes(66)

        def payload(low, high):
            return (
                prefix + struct.pack("!I", low) + media + struct.pack("!I", high)
            )

        with pytest.raises(MarketError) as invalid:
            await peer.call(0x61, payload(4500, 3500))
        assert invalid.value.code == 1001
        assert not await catalog(seller)
        await peer.call(0x61, payload(3500, 4500))
        with pytest.raises(MarketError) as conflict:
            await peer.call(0x61, payload(3500, 4600))
        assert conflict.value.code == 2005
        assert [pricing(row) for row in await catalog(seller)] == [
            ("expected", 3500, 4500)
        ]


async def test_campus_native_offer_requires_both_confirmations(tmp_path):
    import struct
    from gateway.protocol import MarketError

    async with Campus(tmp_path).run() as env:
        seller = await env.sign_in("seller")
        buyer = await env.sign_in("buyer")
        success(await post(seller, "/items", listing()))
        native = env.app.state.sessions[buyer.cookies["mcm_session"]].peer
        await native.call(0x20, struct.pack("!II", 1, 3800))
        # The legacy accept entry must also respect the campus confirmation rule.
        with pytest.raises(MarketError) as error:
            await env.app.state.sessions[seller.cookies["mcm_session"]].peer.call(
                0x21, struct.pack("!I", 1)
            )
        assert error.value.code == 2002
        for party in (buyer, seller):
            success(await post(party, "/offers/1/agree", {"version": 0}))
        assert [
            t["price_cents"]
            for t in success(await buyer.get("/api/exchanges"))["trades"]
        ] == [3800]


@pytest.mark.parametrize("opcode", [0x31, 0x61])
async def test_long_price_request_cannot_create_fixed_price(tmp_path, opcode):
    import struct
    from gateway.protocol import MarketError, field

    async with Campus(tmp_path).run() as env:
        seller = await env.sign_in("seller")
        peer = env.app.state.sessions[seller.cookies["mcm_session"]].peer
        key = b"fixed-price-test"
        prefix = key + bytes([1]) if opcode == 0x61 else b""
        fixed = (
            field("教材", 64) + field("", 256) + struct.pack("!IB", 4000,1) + field(await upload(seller),33) + bytes(66)
        )
        with pytest.raises(MarketError) as invalid:
            await peer.call(opcode, prefix + fixed + bytes(4))
        assert invalid.value.code == 1001
        assert not await catalog(seller)
        if opcode == 0x61:
            with pytest.raises(MarketError) as missing:
                await peer.call(0x63, key)
            assert missing.value.code == 2001
        await peer.call(opcode, prefix + fixed)
        assert [pricing(row) for row in await catalog(seller)] == [
            ("fixed", 4000, None)
        ]


@pytest.mark.parametrize("course", [False, True])
async def test_legacy_market_only_returns_prices_it_can_display(tmp_path, course):
    import struct

    async with Campus(tmp_path).run(course_mode=course) as env:
        if course:
            seller = await env.client()
            success(
                await post(
                    seller,
                    "/register",
                    {"username": "books", "password": "bookshop-12"},
                )
            )
        else:
            seller = await env.sign_in("seller")
        # Two fixed rows separated by enough non-fixed rows to cross a page.
        values = (
            [("fixed", 4000, None), ("expected", 4000, None), ("expected", 3500, 4500)]
            + [("unpriced", None, None)] * 7
            + [("fixed", 3800, None)]
        )
        for mode, low, high in values:
            success(
                await post(
                    seller,
                    "/items",
                    dict(listing(price=low), pricing_mode=mode, price_max_cents=high),
                )
            )
        peer = env.app.state.sessions[seller.cookies["mcm_session"]].peer
        old = success(await seller.get("/api/market"))["items"]
        assert [pricing(row) for row in old] == [values[0], values[-1]]
        # Old enhanced clients send the original 8-byte request.
        first = await peer.call(0x33, struct.pack("!IHBB", 0, 1, 0, 0))
        cursor, count, _ = struct.unpack("!IHH", first[:8])
        assert count == 1 and cursor == 1
        second = await peer.call(0x33, struct.pack("!IHBB", cursor, 1, 0, 0))
        assert struct.unpack_from("!IHHI", second) == (0, 1, 0, len(values))
        full = success(await seller.get("/api/market?pricing=all"))["items"]
        assert [pricing(row) for row in full] == values


async def test_course_gateway_can_read_pre_negotiation_server(tmp_path, monkeypatch):
    from gateway.protocol import MarketError

    async with Campus(tmp_path).run(course_mode=True) as env:
        client = await env.client()
        success(
            await post(
                client, "/register", {"username": "seller", "password": "bookshop-12"}
            )
        )
        success(await post(client, "/items", listing(price=4000)))
        peer = env.app.state.sessions[client.cookies["mcm_session"]].peer
        call = peer.call
        lengths = []

        async def old_call(opcode, payload=b""):
            if opcode == 0x33:
                lengths.append(len(payload))
                if len(payload) != 8:
                    raise MarketError(1001, "invalid message")
            return await call(opcode, payload)

        monkeypatch.setattr(peer, "call", old_call)
        rows = success(await client.get("/api/market?pricing=all"))["items"]
        assert [pricing(row) for row in rows] == [("fixed", 4000, None)]
        assert lengths == [9, 8]
