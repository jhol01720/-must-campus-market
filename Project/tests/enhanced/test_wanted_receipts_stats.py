"""Read back a client's original operation key and count committed response sources."""

import json
import subprocess
import sys

import pytest

from test_campus_architecture import Campus, ROOT, listing, post, success
from test_wanted import private_wish, publish


@pytest.mark.asyncio
async def test_receipts_accept_original_keys_as_path_or_query_after_restart(tmp_path):
    env = Campus(tmp_path)
    key = "mobile/7"
    async with env.run():
        buyer = await env.sign_in("buyer")
        wish = await private_wish(buyer)
        data = {"rule_id": wish, "title": "教材"}
        expected = success(await post(buyer, "/wanted", data, key))
        dotted = success(await post(buyer, "/wanted", data, "../?x#%"))
    env.offset += 61
    async with env.run():
        buyer, seller = await env.sign_in("buyer", "login"), await env.sign_in("seller")
        assert success(await buyer.get("/api/wanted-operations/mobile%2F7")) == expected
        for operation, receipt in [(key, expected), ("../?x#%", dotted)]:
            params = {"key": operation}
            assert (
                success(await buyer.get("/api/wanted-operations", params=params))
                == receipt
            )
            assert (
                await seller.get("/api/wanted-operations", params=params)
            ).status_code == 404


@pytest.mark.asyncio
async def test_response_source_report_counts_successful_responses_once(tmp_path):
    async with Campus(tmp_path).run() as env:
        buyer, seller = await env.sign_in("buyer"), await env.sign_in("seller")
        wid = await publish(buyer, await private_wish(buyer))
        existing = success(await post(seller, "/items", listing()))
        path = f"/wanted/{wid}/responses"
        success(await post(seller, path, {"item_id": existing["item_id"]}, "in-stock"))
        with (ROOT / "tests/enhanced/fixtures/book.jpg").open("rb") as f:
            ref = success(
                await seller.post(
                    "/api/images", files={"file": ("book.jpg", f, "image/jpeg")}
                )
            )["ref"]
        body = {"item": {**listing(), "images": [ref]}}
        first = success(await post(seller, path, body, "photo"))
        assert success(await post(seller, path, body, "photo")) == first
        assert (
            await post(seller, path, {"item_id": existing["item_id"]}, "duplicate")
        ).status_code == 409
        success(await post(buyer, f"/wanted/{wid}/close", {"status": "found"}))
        report = subprocess.run(
            [sys.executable, ROOT / "scripts/wanted_response_stats.py", env.database],
            capture_output=True,
            text=True,
        )
        assert report.returncode == 0, report.stderr
        assert json.loads(report.stdout) == {
            "existing_item": 1,
            "published_with_response": 1,
            "total": 2,
        }
