"""Trusted generation, declaration recovery and local vision preview regressions."""

import hashlib
import io
from pathlib import Path
import pytest
from PIL import Image
from gateway.provenance import DEMO_FINGERPRINT, trusted_generation
from gateway.vision import preview_bytes
from test_campus_architecture import Campus, post, success

FIX = Path(__file__).parent / "fixtures"


def statement(raw):
    return dict(
        state="trusted",
        sha256=hashlib.sha256(raw).hexdigest(),
        claims=["由训练模型生成（trainedAlgorithmicMedia）"],
        roots_sha256=["1" * 64],
        demo_trust=False,
        failures=[],
    )


def test_strictly_bound_credential():
    report = statement(b"example")
    sha = report["sha256"]
    assert trusted_generation(report, sha)
    assert trusted_generation(
        dict(
            report,
            claims=["含模型生成的合成内容（compositeWithTrainedAlgorithmicMedia）"],
        ),
        sha,
    )
    assert not trusted_generation(report, "2" * 64)
    for change in [
        dict(state="positive", score=0.99),
        dict(state="untrusted"),
        dict(state="invalid"),
        dict(failures=["bad"]),
        dict(claims=["编辑（c2pa.edited）"]),
        dict(demo_trust=True),
        dict(roots_sha256=[DEMO_FINGERPRINT, "1" * 64]),
        dict(roots_sha256=[]),
    ]:
        assert not trusted_generation(dict(report, **change), sha)


@pytest.mark.asyncio
async def test_conflicting_source_can_be_corrected_and_edited(tmp_path, monkeypatch):
    monkeypatch.setattr("gateway.media.verify_source", statement)
    async with Campus(tmp_path).run() as env:
        owner = await env.sign_in("xiaoming")
        raw = (FIX / "lamp.jpg").read_bytes()
        ref = success(
            await owner.post(
                "/api/media", files={"file": ("lamp.jpg", raw, "image/jpeg")}
            )
        )["ref"]
        info = success(await owner.get(f"/api/media/{ref}/checks"))
        assert info["actual_conflict"]
        body = dict(
            title="阅读灯",
            price_cents=1200,
            description="桌面用",
            city="zhuhai",
            images=[ref],
            declarations={ref: "actual"},
        )
        denied = await post(owner, "/items", body)
        assert denied.status_code == 422 and "AI 生成或编辑" in denied.json()["detail"]
        rental = await post(
            owner,
            "/rentals/actions",
            dict(
                action="publish",
                title="阅读灯",
                description="桌面用",
                area="zhuhai",
                photo=ref,
                rate_kind="free",
                deposit_kind="none",
            ),
        )
        assert rental.status_code == 422 and "实拍" in rental.json()["detail"]
        listing = success(
            await post(owner, "/items", dict(body, declarations={ref: "ai"}))
        )
        edit = await post(
            owner, f"/items/{listing['item_id']}/edit", dict(body, version=1)
        )
        assert edit.status_code == 422 and "AI 生成或编辑" in edit.text


@pytest.mark.asyncio
async def test_demo_label_does_not_block_and_cache_stays_in_session(
    tmp_path, monkeypatch
):
    monkeypatch.setattr(
        "gateway.media.verify_source", lambda raw: dict(statement(raw), demo_trust=True)
    )
    async with Campus(tmp_path).run() as env:
        seller = await env.sign_in("seller")
        raw = (FIX / "book.jpg").read_bytes()
        ref = success(
            await seller.post(
                "/api/media", files={"file": ("book.jpg", raw, "image/jpeg")}
            )
        )["ref"]
        body = dict(
            title="书",
            price_cents=1000,
            city="zhuhai",
            images=[ref],
            declarations={ref: "actual"},
        )
        success(await post(seller, "/items", body))
        from gateway.vision import Draft

        calls = []

        async def describe(paths):
            calls.append(paths)
            return Draft(title="书", description="深色封面")

        env.app.state.vision.enabled = True
        env.app.state.vision.describe = describe
        for version in (1, 2):
            request = dict(images=[ref], draft_id="local", version=version)
            job = success(await post(seller, "/vision", request))
            answer = success(
                await seller.get("/api/vision/" + job["job_id"] + "?wait=true")
            )
            assert answer["status"] == "done" and answer["version"] == version
        assert len(calls) == 1
        buyer = await env.sign_in("buyer")
        assert (await post(buyer, "/vision", request)).status_code == 403


def test_small_inference_copy_keeps_original(tmp_path):
    source = tmp_path / "raw.jpg"
    image = Image.new("RGB", (3000, 1500))
    exif = Image.Exif()
    exif[274] = 6
    exif[270] = "test"
    image.save(source, exif=exif)
    original = source.read_bytes()
    with Image.open(io.BytesIO(preview_bytes(source))) as reduced:
        assert reduced.size == (336, 672)
        assert not reduced.getexif()
    assert source.read_bytes() == original


def test_accessory_suggestions_keep_visible_details_only():
    import json
    from gateway.vision import safe_draft

    draft = safe_draft(
        json.dumps({"title": "粉色水晶手链", "description": "透明珠子，配铜质挂件"})
    )
    assert draft.title == "粉色手链" and draft.description == "透明珠子"
    draft = safe_draft(
        json.dumps({"title": "玉手链", "description": "淡青玉珠串，配绿玉坠"})
    )
    assert "淡青" in draft.description and "玉" not in draft.title + draft.description
    draft = safe_draft(json.dumps({"title": "水晶球", "description": "玻璃摆件"}))
    assert draft.title == "水晶球"


@pytest.mark.asyncio
async def test_fast_preview_falls_back_locally_on_startup_error(monkeypatch):
    from gateway.vision import Vision
    from types import SimpleNamespace

    monkeypatch.delenv("MCM_VISION_DISABLED", raising=False)
    monkeypatch.setenv("MCM_FAST_VISION", "0")
    vision = Vision()
    assert vision.preview is None
    log = []

    async def incompatible(*args):
        log.append("start")
        raise OSError("missing")

    async def cleanup():
        log.append("close")

    async def local(**request):
        log.append("fallback")
        raw = request["messages"][-1]["images"][0]
        assert isinstance(raw, bytes)
        assert max(Image.open(io.BytesIO(raw)).size) <= 672
        return SimpleNamespace(
            message=SimpleNamespace(content='{"title":"台灯","description":"红色"}')
        )

    vision.preview = SimpleNamespace(draft=incompatible, close=cleanup)
    monkeypatch.setattr(vision.client, "chat", local)
    try:
        assert (await vision.describe([FIX / "lamp.jpg"])).title == "台灯"
        assert log == ["start", "close", "fallback"]
    finally:
        await vision.close()


@pytest.mark.asyncio
async def test_phone_pairing_guards_whole_copy(tmp_path):
    import time
    from fastapi import FastAPI
    import httpx
    from scripts.phone_study import Paired

    app = FastAPI()

    @app.get("/study")
    def protected():
        return {"paired": True}

    gate = Paired(app, "testserver", "pair-key", time.time() + 100, tmp_path / "trace")
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=gate), base_url="http://testserver"
    ) as client:
        assert (await client.get("/study")).status_code == 403
        assert (await client.get("/api/health")).status_code == 403
        headers = {"origin": "http://testserver"}
        assert (
            await client.post("/pair", content="wrong", headers=headers)
        ).status_code == 403
        assert (
            await client.post(
                "/pair",
                content="pair-key",
                headers={"origin": "https://example.invalid"},
            )
        ).status_code == 403
        paired = await client.post("/pair", content="pair-key", headers=headers)
        assert paired.is_success and "httponly" in paired.headers["set-cookie"].lower()
        assert (await client.get("/study")).json() == {"paired": True}
        assert (
            await client.get("/study", headers={"Host": "example.invalid"})
        ).status_code == 403
        gate.deadline = 0
        assert (await client.get("/study")).status_code == 403
        trace = (tmp_path / "trace").read_text()
        assert "pair-key" not in trace and gate.token not in trace
