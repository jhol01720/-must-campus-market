"""Open the previous delivery's actual campus SQLite schema and completed order."""
from contextlib import closing
import gzip
from pathlib import Path
import sqlite3

import pytest

from test_campus_architecture import Campus, post, success


@pytest.mark.asyncio
async def test_saved_order_still_readable_and_supports_after_sale(tmp_path):
    env = Campus(tmp_path)
    source = Path(__file__).parent / "fixtures/completed-order.sql.gz"
    with closing(sqlite3.connect(env.database)) as db, gzip.open(source, "rt") as old:
        db.executescript(old.read())
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    env.offset = 120
    async with env.run():
        buyer = await env.sign_in("buyer", "login")
        seller = await env.sign_in("seller", "login")
        [trade] = success(await buyer.get("/api/exchanges"))["trades"]
        assert (trade["trade_id"], trade["state"], trade["price_cents"]) == (1, 3, 3800)
        terms = success(await buyer.get("/api/trades/1/terms"))
        assert terms == success(await seller.get("/api/trades/1/terms"))
        assert (terms["item"]["title"], terms["item"]["city"], terms["item"]["price_cents"]) == ("教材", "zhuhai", 4000)
        assert success(await seller.get("/api/offers/1/conversation"))["messages"][-1]["text"] == "38 可以吗"
        case = success(await post(buyer, "/trades/1/after-sale", {"action":"open", "version":0, "note":"旧订单核对缺页"}))
        assert case["state"] == "open"
        assert success(await seller.get("/api/trades/1/after-sale")) == case
