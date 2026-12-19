import io
import json
import zipfile

import pytest
from test_campus_architecture import Campus, post, success
from test_evidence_media import upload


@pytest.mark.asyncio
async def test_only_parties_download_this_orders_files_and_missing_manifest(
    tmp_path, monkeypatch
):
    env = Campus(tmp_path)
    monkeypatch.setenv("MCM_CASE_STAFF_IDS", "24")
    async with env.run():
        seller, buyer, staff, other = [
            await env.sign_in(n) for n in ("seller", "buyer", "staff", "other")
        ]
        cover = (await upload(seller, "book.jpg"))["ref"]
        evidence = (await upload(buyer, "ssd-256.mp4"))["ref"]
        success(
            await post(
                seller,
                "/items",
                {
                    "city": "zhuhai",
                    "title": "512 GB",
                    "images": [cover],
                    "price_cents": 3800,
                },
            )
        )
        success(await post(buyer, "/items/1/offers", {"price_cents": 3800}))
        for c in (seller, buyer):
            success(await post(c, "/offers/1/agree"))
        success(await post(buyer, "/trades/1/complete"))
        success(await post(buyer, "/offers/1/attachments", {"ref": evidence}))
        case = success(
            await post(
                buyer,
                "/incidents",
                {
                    "trade_id": 1,
                    "fact_key": "容量",
                    "note": "256 GB",
                    "media": [evidence],
                },
            )
        )
        cid = case["case_id"]
        success(
            await post(
                staff,
                f"/incidents/{cid}/actions",
                {"version": case["version"], "action": "claim"},
            )
        )
        path = f"/api/incidents/{cid}/export.zip"
        for c in (buyer, seller):
            response = await c.get(path)
            assert (
                response.status_code == 200
                and response.headers["content-type"] == "application/zip"
            )
            with zipfile.ZipFile(io.BytesIO(response.content)) as bundle:
                report = json.loads(bundle.read("case.json"))
                assert report["trade_id"] == 1 and report["missing_media"] == []
                assert report["terms"]["item"]["title"] == "512 GB"
                assert sorted(bundle.namelist()) == sorted(
                    ["case.json", f"media/{cover}.jpg", f"media/{evidence}.mp4"]
                )
                assert bundle.read(f"media/{evidence}.mp4")[4:8] == b"ftyp"
        for c in (staff, other):
            assert (await c.get(path)).status_code in (403, 404)
        store = env.app.state.media
        meta_path = store.file(cover, ".json")
        meta = json.loads(meta_path.read_text())
        meta["user_id"] = 999
        meta_path.write_text(json.dumps(meta))
        store.variant(evidence, "play").write_bytes(b"truncated")
        with zipfile.ZipFile(io.BytesIO((await buyer.get(path)).content)) as bundle:
            assert set(json.loads(bundle.read("case.json"))["missing_media"]) == {
                evidence,
                cover,
            }
            assert bundle.namelist() == ["case.json"]
        meta["user_id"] = 22
        meta_path.write_text(json.dumps(meta))
        store.variant(evidence, "play").unlink()
        with zipfile.ZipFile(io.BytesIO((await buyer.get(path)).content)) as bundle:
            assert json.loads(bundle.read("case.json"))["missing_media"] == [evidence]
