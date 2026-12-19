"""Run forensic rule tests in the same isolated interpreter as the worker."""

import json
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from scripts.prepare_detection_samples import write_video

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / ".tools/detector/bin/python"


def analyze(path, kind, fraction=0.5, detect_white=False):
    if not PYTHON.exists():
        pytest.skip("install the detector using scripts/setup_media_detection.sh")
    code = """
import json, sys
from pathlib import Path
from gateway.media_detection import analyze
def score(image):
    if sys.argv[4] == "True":
        from PIL import ImageOps
        crop = ImageOps.fit(image, (224,224)) if image.size == (224,224) else image.crop(((image.width-224)//2,(image.height-224)//2,(image.width+224)//2,(image.height+224)//2))
        return .9 if max(crop.convert("L").getdata())>230 else .001
    return .001
print(json.dumps(analyze(Path(sys.argv[1]), sys.argv[2], score, float(sys.argv[3]))))
"""
    run = subprocess.run(
        [str(PYTHON), "-c", code, str(path), kind, str(fraction), str(detect_white)],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(run.stdout)


def test_transient_has_localized_evidence_with_actual_neighbors(tmp_path):
    plain = Image.new("RGB", (640, 480), "gray")
    edit = plain.copy()
    ImageDraw.Draw(edit).rectangle((380, 280, 435, 311), fill="black")
    file = tmp_path / "video.mp4"
    write_video(file, (edit if 48 <= i < 52 else plain for i in range(120)), 10)
    main = analyze(file, "video")
    assert main["state"] == "positive"
    (signal,) = main["frames"][2]["signals"]
    assert signal["kind"] == "transient" and signal["reference_seconds"] == [3, 7]
    assert signal["box"][0] == pytest.approx(380 / 640, abs=0.02)
    assert main["frames"][2]["score"] == 0.001
    assert analyze(file, "video", 0.25)["state"] == "negative"


def test_a_full_scene_change_is_not_a_local_edit(tmp_path):
    file = tmp_path / "cut.mp4"
    write_video(
        file,
        (
            Image.new("RGB", (640, 480), "white" if 20 <= i < 30 else "black")
            for i in range(60)
        ),
        10,
    )
    assert analyze(file, "video")["state"] == "negative"


def test_texture_copy_returns_two_locations_but_uniform_patches_do_not(tmp_path):
    import random

    rng = random.Random(629)
    plain = Image.new("RGB", (480, 360), "gray")
    draw = ImageDraw.Draw(plain)
    for _ in range(430):
        x, y = rng.randrange(23, 153), rng.randrange(35, 160)
        draw.ellipse((x, y, x + 4, y + 4), fill=rng.choice(["white", "black", "green"]))
    file = tmp_path / "image.png"
    plain.save(file)
    assert analyze(file, "image")["state"] == "negative"
    plain.paste(plain.crop((20, 30, 160, 170)), (247, 182))
    plain.save(file)
    result = analyze(file, "image")
    assert result["state"] == "positive"
    (cue,) = result["signals"]
    assert cue["kind"] == "copy" and cue["matches"] >= 6
    assert cue["box"] != cue["reference_box"]
    assert result["score"] == 0.001


def test_both_views_cover_an_off_center_subject(tmp_path):
    file = tmp_path / "off-center.png"
    image = Image.new("RGB", (640, 320), "gray")
    ImageDraw.Draw(image).rectangle((10, 30, 50, 70), fill="white")
    image.save(file)
    result = analyze(file, "image", detect_white=True)
    assert result["views"] == {"center": 0.001, "whole": 0.9}
    assert result["state"] == "positive"


def test_generation_frame_votes_need_distinct_times():
    from gateway import media_detection as det

    one = [{"seconds": 0.5, "score": 0.1, "diffusion_score": 0.96}] + [
        {"seconds": float(i), "score": 0.1, "diffusion_score": 0.1} for i in range(1, 6)
    ]
    assert det.video_state(one) == "negative"
    one[-1].update(seconds=0.5, diffusion_score=0.97)
    assert det.video_state(one) == "negative"
    one[-1]["seconds"] = 5.5
    assert det.video_state(one) == "positive"


def test_artificial_logit_is_index_zero_and_normalized_stably():
    from gateway import media_generation as det

    assert det.artificial_score([1002.0, 1000.0]) == pytest.approx(0.880797, abs=1e-6)
    assert det.artificial_score([-1004.0, -1000.0]) < 0.05
