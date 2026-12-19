"""Category metadata follows publication, filtering, and database restarts."""
import pytest

from transaction_support import Server
from test_campus_architecture import Campus, LOOPBACK, SERVER, listing, post, success

pytestmark = pytest.mark.asyncio


async def test_category_publication_and_filter_before_cursor(tmp_path):
    env = Campus(tmp_path)
    with Server(SERVER, tmp_path, extra_args=LOOPBACK) as legacy:
        legacy_id = legacy.peer("user1").post(title="旧教材", price=4000).item_id
    areas = ("zhuhai", "macau_campus", "macau_offcampus")
    ids = {}
    async with env.run():
        seller = await env.sign_in("owner")
        buyer = await env.sign_in("shopper")
        for area in areas:
            body = dict(listing(area), category="book")
            published = success(await post(seller, "/items", body, area))
            ids[area] = published["item_id"]
            assert published["category"] == "book"
            assert success(await post(seller, "/items", body, area)) == published
            assert (await post(seller, "/items", dict(body, category="electric"), area)).status_code == 409
            assert success(await seller.get("/api/publications/" + area))["category"] == "book"
            assert success(await buyer.get(f"/api/items/{ids[area]}"))["category"] == "book"
            for update in ({}, {"category": "electric"},
                           {"category": "book", "price_cents": 4001},
                           {"category": "book", "title": "台灯"}):
                success(await post(seller, "/items", dict(listing(area), **update)))
        assert (await post(seller, "/items", dict(listing(), category="invalid"))).status_code == 422

    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("shopper", "login")
        params = dict(category="book", q="教材", max_price=4000, limit=1)
        before = 0
        for area in reversed(areas):
            page = success(await buyer.get("/api/catalog", params=dict(params, before=before)))
            assert [row["item_id"] for row in page["items"]] == [ids[area]]
            assert page["items"][0]["category"] == "book"
            before = page["next_before"]
            regional = success(await buyer.get("/api/catalog", params=dict(params, city=area)))
            assert [row["item_id"] for row in regional["items"]] == [ids[area]]
            assert regional["next_before"] == 0
        assert before == 0
        empty = success(await buyer.get("/api/catalog", params=dict(params, before=ids["zhuhai"])))
        assert (empty["items"], empty["next_before"]) == ([], 0)
        unfiltered = success(await buyer.get("/api/catalog", params={"q": "教材", "city": "zhuhai"}))
        assert any("category" not in row for row in unfiltered["items"])
        old = success(await buyer.get("/api/catalog", params={"q": "旧教材"}))
        assert [row["item_id"] for row in old["items"]] == [legacy_id]
        assert "category" not in old["items"][0]
        old_filtered = success(await buyer.get("/api/catalog", params={"q": "旧教材", "category": "book"}))
        assert (old_filtered["items"], old_filtered["next_before"]) == ([], 0)
