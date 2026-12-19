"""A01 raw credential and upload-isolation tests. No filename carries a label."""

import asyncio
import hashlib
import threading
from pathlib import Path

import pytest

from gateway.media import MediaStore
from test_campus_architecture import Campus, success

FIX = Path(__file__).parent / "fixtures"
SAMPLES = Path(__file__).parents[2] / "tests/results/media/source"


def test_failed_verifier_keeps_valid_media(tmp_path, monkeypatch):
    monkeypatch.setenv("MCM_C2PATOOL", str(tmp_path / "absent"))
    raw = (FIX / "book.jpg").read_bytes()
    media = MediaStore(tmp_path)
    ref = media.save(raw, 1)
    report = media.metadata(ref).get("provenance", {})
    assert report.get("state") == "failed"
    assert report["sha256"] == hashlib.sha256(raw).hexdigest()
    assert report["reason"] and media.variant(ref, "original").read_bytes() == raw


@pytest.mark.asyncio
async def test_slow_source_check_does_not_serialize_uploads(tmp_path):
    env = Campus(tmp_path)
    raw = (FIX / "book.jpg").read_bytes()
    entered, resume = threading.Event(), threading.Event()

    def slow_check(data):
        if data == raw:
            entered.set()
            resume.wait(12)

    async with env.run():
        seller = await env.sign_in("seller")
        env.app.state.media.inspect_source = slow_check

        def upload(data, op):
            return seller.post(
                "/api/media",
                files={"file": ("upload", data)},
                headers={"x-operation-id": op},
            )

        slow = asyncio.create_task(upload(raw, "slow"))
        try:
            assert await asyncio.to_thread(entered.wait, 3)
            fast = await asyncio.wait_for(
                upload((FIX / "ssd-256.mp4").read_bytes(), "fast"), timeout=3
            )
            assert success(fast)["kind"] == "video"
        finally:
            resume.set()
            ref = success(await slow)["ref"]
        simultaneous = await asyncio.gather(
            upload(raw, "new-op"), upload(raw, "new-op")
        )
        new_refs = {success(response)["ref"] for response in simultaneous}
        assert len(new_refs) == 1 and ref not in new_refs
        # Slow, fast and new-op are the only three committed uploads.
        assert len(list((tmp_path / "media").glob("*.source"))) == 3
        same, repeat = await asyncio.gather(upload(raw, "slow"), upload(raw, "slow"))
        assert success(same)["ref"] == success(repeat)["ref"] == ref
        assert (
            await upload((FIX / "ssd-256.mp4").read_bytes(), "slow")
        ).status_code == 409


@pytest.mark.parametrize(
    ("sample", "anchor", "expected"),
    [
        ("signed.jpg", "root", "trusted"),
        ("signed.mp4", "root", "trusted"),
        ("signed.jpg", "other", "untrusted"),
        ("tampered.jpg", "root", "invalid"),
        ("plain", "root", "absent"),
    ],
)
def test_originals_with_real_c2patool(tmp_path, monkeypatch, sample, anchor, expected):
    import os
    import shutil

    binary = os.environ.get("MCM_C2PATOOL") or shutil.which("c2patool")
    bundled = Path(__file__).parents[2] / ".tools/c2patool/c2patool"
    if not binary and not bundled.is_file():
        pytest.skip("Install c2patool with scripts/install_c2patool.py")
    monkeypatch.setenv("MCM_C2PA_ROOT", str(SAMPLES / f"{anchor}.pem"))
    raw = ((FIX / "book.jpg") if sample == "plain" else (SAMPLES / sample)).read_bytes()
    store = MediaStore(tmp_path)
    ref = store.save(raw, 1)
    result = store.metadata(ref).get("provenance", {})
    assert result.get("state") == expected
    assert result["sha256"] == hashlib.sha256(raw).hexdigest()
    assert result["tool"].startswith("c2patool ")
    assert result["checked_at"] and result["trust_sha256"] and result["tool_sha256"]
    assert result["report_sha256"]
    if expected in {"trusted", "untrusted"}:
        assert "编辑（c2pa.edited）" in result["claims"]
        assert result["signer"] == "Media Classroom Editor"
    if expected == "invalid":
        assert "assertion.dataHash.mismatch" in result["failures"]
    if expected == "trusted":
        assert store.variant(ref, "play").read_bytes() != raw
        assert store.metadata(ref)["provenance"] == result


def test_foreign_source_type_name_does_not_acquire_iptc_meaning():
    from gateway.provenance import action_claims

    manifest = {
        "assertions": [
            {
                "label": "c2pa.actions.v2",
                "data": {
                    "actions": [
                        {
                            "action": "c2pa.created",
                            "digitalSourceType": "https://classroom.invalid/trainedAlgorithmicMedia",
                        }
                    ]
                },
            }
        ]
    }
    assert not any("由训练模型生成" in s for s in action_claims(manifest))


def test_demo_status_requires_exact_classroom_trust_policy(tmp_path, monkeypatch):
    from gateway.provenance import verify_source

    bundle = tmp_path / "roots.pem"
    bundle.write_bytes(
        (SAMPLES / "root.pem").read_bytes() + (SAMPLES / "other.pem").read_bytes()
    )
    monkeypatch.setenv("MCM_C2PA_ROOT", str(bundle))
    report = verify_source((SAMPLES / "signed.jpg").read_bytes())
    assert report.get("demo_trust") is False
    assert len(report["roots_sha256"]) == 2
