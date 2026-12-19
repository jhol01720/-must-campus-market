"""Old-format wishes must survive migration without creating public posts."""
import os
from pathlib import Path

import pytest

import test_campus_architecture as campus
from test_campus_architecture import Campus, listing, post, success


@pytest.mark.asyncio
async def test_preexisting_wish_remains_private_and_matches(tmp_path, monkeypatch):
    env = Campus(tmp_path)
    # Optionally exercise the exact pre-upgrade campus executable. The default
    # uses the supported historical snapshot format, produced by course mode.
    previous = os.environ.get("MCM_PRE_WANTED_SERVER")
    with monkeypatch.context() as patch:
        if previous:
            patch.setattr(campus, "SERVER", Path(previous).resolve())
        async with env.run(course_mode=not previous):
            if previous:
                buyer = await env.sign_in("buyer")
            else:
                buyer = await env.client()
                success(await post(buyer, "/register", {"username": "buyer", "password": "campus-book-42"}))
            wish = success(await post(buyer, "/wishes", {"keywords": "计算机网络", "max_price": 4000}))
    env.offset += 61
    async with env.run():
        buyer = await env.sign_in("buyer", "login" if previous else "bind",
                                  legacy_password=None if previous else "campus-book-42")
        seller = await env.sign_in("seller")
        for client in (seller, buyer):
            assert success(await client.get("/api/wanted"))["posts"] == []
        assert success(await seller.get("/api/inbox"))["wishes"] == []
        assert success(await buyer.get("/api/inbox"))["wishes"] == [wish]
        iid = success(await post(seller, "/items", listing(title="计算机网络", price=4000)))["item_id"]
        inbox = success(await buyer.get("/api/inbox"))
        assert [notice["item_id"] for notice in inbox["notices"]] == [iid]
        assert success(await seller.get("/api/wanted"))["posts"] == []
