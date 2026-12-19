"""BB-11 public item locations, backed by the campus server and an imported snapshot."""

import pytest

from transaction_support import Server
from test_campus_architecture import (
    Campus,
    LOOPBACK,
    SERVER,
    catalog,
    listing,
    post,
    success,
)

pytestmark = pytest.mark.asyncio


async def test_bb11_public_location_and_catalog_filters(tmp_path):
    env = Campus(tmp_path)
    with Server(SERVER, tmp_path, extra_args=LOOPBACK) as old:
        missing = old.peer("user1").post(title="旧物无地点").item_id
    areas = ("zhuhai", "macau_campus", "macau_offcampus")
    async with env.run():
        seller = await env.sign_in("owner")
        buyer = await env.sign_in("shopper")
        for area in areas:
            item = success(await post(seller, "/items", listing(area, "台灯"), area))
            assert item["city"] == area
            assert (
                success(await seller.get("/api/publications/" + area))["city"] == area
            )
            assert (
                success(await buyer.get(f"/api/items/{item['item_id']}"))["city"]
                == area
            )
        for area, title, price in (
            ("macau", "旧版商品", 2000),
            ("macau_campus", "台灯", 4001),
            ("zhuhai", "椅子", 4000),
        ):
            success(await post(seller, "/items", listing(area, title, price)))

        for area, expected in (
            ("all", areas[::-1]),
            ("zhuhai", areas[:1]),
            ("macau", areas[1:][::-1]),
            ("macau_campus", areas[1:2]),
            ("macau_offcampus", areas[2:]),
        ):
            rows = await catalog(buyer, area, limit=1, q="台灯", max_price=4000)
            assert [row["city"] for row in rows] == list(expected)
        for area, expected in (
            ("all", ["macau"]),
            ("macau", ["macau"]),
            ("macau_campus", []),
            ("macau_offcampus", []),
        ):
            assert [
                r["city"] for r in await catalog(buyer, area, q="旧版商品")
            ] == expected
        assert (
            success(await buyer.get(f"/api/items/{missing}"))["city"] == "unspecified"
        )
        assert [r["item_id"] for r in await catalog(buyer, q="旧物无地点")] == [missing]
        for area in ("macau", *areas):
            assert await catalog(buyer, area, q="旧物无地点") == []


async def test_reserved_and_sold_item_keep_their_published_area(tmp_path):
    env = Campus(tmp_path)
    area = "macau_offcampus"
    async with env.run():
        seller = await env.sign_in("seller")
        buyer = await env.sign_in("buyer")
        outsider = await env.sign_in("outsider")
        item = success(await post(seller, "/items", listing(area, "台灯")))
        iid = item["item_id"]

        async def reserve():
            offer = success(
                await post(buyer, f"/items/{iid}/offers", {"price_cents": 3800})
            )
            path = f"/offers/{offer['offer_id']}/agree"
            success(await post(seller, path))
            return success(await post(buyer, path))["trade_id"]

        async def public_rows(**filters):
            return success(await outsider.get("/api/catalog", params=filters))["items"]

        tid = await reserve()
        reserved = {**item, "state": 2}
        assert await public_rows() == [reserved]
        for city in ("all", "macau", area):
            assert await public_rows(city=city, q="台灯", max_price=4000) == [reserved]
        for filters in ({"city": "zhuhai"}, {"city": "macau_campus"}, {"q": "椅子"},
                        {"max_price": 3999}, {"scope": "available"}, {"scope": "mine"}):
            assert await public_rows(**filters) == []
        public = success(await outsider.get(f"/api/items/{iid}"))
        assert public == {**reserved, "active_offer_id": None}
        assert (await post(outsider, f"/items/{iid}/inquiry")).status_code == 409
        assert (await post(outsider, f"/items/{iid}/offers", {"price_cents": 4000})).status_code == 409
        assert [r["item_id"] for r in await catalog(seller, "macau", "mine")] == [iid]
        terms = success(await buyer.get(f"/api/trades/{tid}/terms"))
        assert (terms["item"]["city"], terms["price_cents"]) == (area, 3800)

        success(await post(buyer, f"/trades/{tid}/cancel"))
        assert await public_rows() == []
        success(await post(seller, f"/trades/{tid}/relist"))
        assert await public_rows(city=area, q="台灯", max_price=4000) == [item]
        tid = await reserve()
        success(await post(buyer, f"/trades/{tid}/complete"))
        assert await public_rows() == []

    env.offset += 61
    async with env.run():
        outsider = await env.sign_in("outsider", "login")
        public = success(await outsider.get(f"/api/items/{iid}"))
        assert (public["city"], public["state"], public["price_cents"]) == (
            area,
            3,
            4000,
        )
