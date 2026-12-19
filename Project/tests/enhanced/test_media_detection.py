import json
import os
import subprocess
import sys

import av
import pytest
from PIL import Image


def test_missing_weights_returns_structured_failure(tmp_path):
    source = tmp_path / "camera.jpg"
    Image.new("RGB", (230, 240)).save(source)
    result = subprocess.run(
        [sys.executable, "-m", "gateway.media_detection", str(source), "image"],
        env={**os.environ, "MCM_DETECTION_MODEL_DIR": str(tmp_path / "absent")},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["state"] == "failed"
    assert "权重" in report["reason"]
    assert "score" not in report


def test_frame_timeline_and_edited_interval(tmp_path):
    from gateway.media_detection import sample_video

    source = tmp_path / "edit.mp4"
    with av.open(str(source), "w") as out:
        stream = out.add_stream("libx264", rate=10)
        stream.width = stream.height = 64
        stream.pix_fmt = "yuv420p"
        for i in range(120):
            im = Image.new("RGB", (64, 64), "white" if 48 <= i < 52 else "black")
            frame = av.VideoFrame.from_image(im)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    samples = sample_video(source)
    assert [s["seconds"] for s in samples] == pytest.approx([1, 3, 5, 7, 9, 11])
    assert samples[2]["image"].getpixel((20, 20))[0] > 220
    paired = sample_video(source, fraction=0.25)
    assert paired[2]["seconds"] == pytest.approx(4.5)
    assert paired[2]["image"].getpixel((20, 20))[0] < 30


@pytest.mark.parametrize(
    ("scores", "want"),
    [
        ([0.1, 0.5, None], "positive"),
        ([0.4, None, 0.49], "unknown"),
        ([0.1] * 6, "negative"),
    ],
)
def test_video_state(scores, want):
    from gateway.media_detection import video_state

    assert video_state([{"score": n} for n in scores]) == want


def test_stats_distinguish_unknown_by_ground_truth():
    from scripts.evaluate_media_detection import summarize

    data = [
        (True, "positive"),
        (True, "unknown"),
        (False, "negative"),
        (False, "positive"),
        (False, "failed"),
    ]
    records = [
        {
            "positive": label,
            "result": {"state": state, "reason": "未取得帧", "elapsed_ms": 1},
        }
        for label, state in data
    ]
    row = summarize(records)
    assert (row["tp"], row["fp"], row["tn"], row["fn"]) == (1, 1, 1, 0)
    assert (row["unknown_positive"], row["unknown_negative"]) == (1, 1)
    assert (row["fpr"], row["fnr"], row["unknown_rate"]) == (0.5, 0, 0.4)
    assert summarize([])["fpr"] is None


def test_paired_sample_cli_preserves_worker_contract(tmp_path):
    command = [
        sys.executable,
        "-m",
        "gateway.media_detection",
        str(tmp_path),
        "video",
        "--sample-position",
        "0.25",
    ]
    run = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "MCM_DETECTION_MODEL_DIR": str(tmp_path)},
    )
    assert run.returncode == 0, run.stderr
    assert json.loads(run.stdout)["state"] == "failed"


def test_variable_rate_nonzero_origin_keeps_frames_on_segment_boundaries(tmp_path):
    from fractions import Fraction
    from gateway.media_detection import sample_video

    source = tmp_path / "offset.mp4"
    with av.open(str(source), "w") as out:
        stream = out.add_stream("libx264", rate=10)
        stream.width = stream.height = 32
        stream.pix_fmt = "yuv420p"
        stream.options = {"bf": "0"}
        for tick in (4, 14, 24, 44, 54, 63):
            frame = av.VideoFrame.from_image(Image.new("RGB", (32, 32)))
            frame.pts, frame.time_base = tick, Fraction(1, 10)
            for packet in stream.encode(frame):
                out.mux(packet)
        for packet in stream.encode():
            out.mux(packet)
    items = sample_video(source)
    assert [item.get("seconds") for item in items] == [0, 1, 2, None, 4, 5.9]
    assert "reason" in items[3]
