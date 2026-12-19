"""Validate actual bytes, retain source evidence, and serve decoded previews."""

import io
import json
import os
import re
import secrets
import sqlite3
from dataclasses import dataclass
from collections.abc import Callable
from contextlib import closing
import time
import warnings
from pathlib import Path

import av
from PIL import Image, ImageOps, UnidentifiedImageError

from .provenance import verify_source


@dataclass
class PreparedMedia:
    raw: bytes
    poster: bytes
    clip: bytes | None
    source: dict
    provenance: dict


MAX_BYTES = 5 * 1024 * 1024
MAX_VIDEO = 30 * 1024 * 1024
MAX_PIXELS = 20_000_000
REF = re.compile(r"^[a-f0-9]{32}$")


def jpeg(image):
    image = image.convert("RGB")
    image.info.clear()
    image.thumbnail((1600, 1600))
    output = io.BytesIO()
    image.save(output, "JPEG", quality=88)
    return output.getvalue()


def photo(raw):
    if not raw or len(raw) > MAX_BYTES:
        raise ValueError("每张图片不能超过 5 MB")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as probe:
                if (
                    probe.format not in ("JPEG", "PNG", "WEBP")
                    or getattr(probe, "n_frames", 1) != 1
                ):
                    raise ValueError("支持静态 JPG、PNG 和 WebP 图片")
                if probe.width * probe.height > MAX_PIXELS:
                    raise ValueError("图片不能超过 2000 万像素")
                probe.verify()
            with Image.open(io.BytesIO(raw)) as image:
                source = {
                    "format": image.format,
                    "width": image.width,
                    "height": image.height,
                    "has_editor_tag": bool(image.getexif().get(305)),
                }
                return jpeg(ImageOps.exif_transpose(image)), None, source
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        raise ValueError("图片无法读取，请换一张照片") from None


def video(raw):
    if len(raw) > MAX_VIDEO:
        raise ValueError("视频不能超过 30 MiB")
    if raw[8:12] in (b"qt  ", b"3gp4", b"3gp5"):
        raise ValueError("请选择 MP4 视频")
    try:
        with av.open(io.BytesIO(raw), format="mp4") as src:
            vids, aud = src.streams.video, src.streams.audio
            if (
                len(vids) != 1
                or len(aud) > 1
                or len(src.streams) != len(vids) + len(aud)
                or vids[0].codec_context.name != "h264"
                or any(s.codec_context.name != "aac" for s in aud)
            ):
                raise ValueError("请选择 H.264 MP4，可带 AAC 音轨")
            if not src.duration or not 0 < src.duration <= 30 * av.time_base:
                raise ValueError("视频时长须在 30 秒以内")
            v = vids[0]
            if not v.width or v.width * v.height > MAX_PIXELS:
                raise ValueError("视频画面尺寸超限")
            source = {
                "format": "MP4",
                "width": v.width,
                "height": v.height,
                "duration": src.duration / av.time_base,
            }
            poster = None
            for frame in src.decode():
                if frame.is_corrupt or frame.time is None or frame.time > 30:
                    raise ValueError("视频帧或时长无效")
                if isinstance(frame, av.VideoFrame) and poster is None:
                    poster = jpeg(frame.to_image())
            if not poster:
                raise ValueError("视频缺少可播放的画面")
        output = io.BytesIO()
        with (
            av.open(io.BytesIO(raw), format="mp4") as src,
            av.open(output, "w", format="mp4") as dest,
        ):
            streams = {s.index: dest.add_stream_from_template(s) for s in src.streams}
            for packet in src.demux():
                if packet.dts is not None:
                    packet.stream = streams[packet.stream.index]
                    dest.mux(packet)
        return poster, output.getvalue(), source
    except (av.FFmpegError, EOFError, OverflowError):
        raise ValueError("视频无法解码，请检查 MP4 文件") from None


class MediaStore:
    def __init__(self, root, *, inspect_source: Callable[[bytes], None] | None = None):
        self.root = Path(root)
        self.inspect_source = inspect_source
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    def file(self, ref, ext):
        if not REF.fullmatch(ref):
            raise ValueError("无效媒体引用")
        return self.root / (ref + ext)

    def metadata(self, ref):
        try:
            value = json.loads(self.file(ref, ".json").read_text())
        except (OSError, json.JSONDecodeError):
            raise ValueError("媒体不存在") from None
        value.setdefault("kind", "image")
        return value

    def record_missing(self, ref, variant):
        # This local storage-health log remains available even when the asset sidecar is gone.
        with closing(sqlite3.connect(self.root / "health.sqlite3")) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS missing(ref TEXT,variant TEXT,first_seen INTEGER,"
                "last_seen INTEGER,PRIMARY KEY(ref,variant))"
            )
            db.execute(
                "INSERT INTO missing VALUES(?,?,unixepoch(),unixepoch()) ON CONFLICT(ref,variant) "
                "DO UPDATE SET last_seen=excluded.last_seen",
                (ref, variant),
            )

    def complete_file(self, ref, variant, meta):
        file = self.variant(ref, variant)
        expected = meta.get("sizes", {}).get(variant)
        try:
            return file.is_file() and (
                expected is None or file.stat().st_size == expected
            )
        except FileNotFoundError:
            return False

    def display_kind(self, ref):
        try:
            meta = self.metadata(ref)
            kind = meta["kind"]
        except ValueError:
            self.record_missing(ref, "metadata")
            return "missing"
        for variant in ("poster", "play"):
            if not self.complete_file(ref, variant, meta):
                self.record_missing(ref, variant)
                return "missing"
        return kind

    def owned(self, refs, user):
        if len(refs) > 3 or len(set(refs)) != len(refs):
            raise ValueError("最多三张不同照片或视频")
        for ref in refs:
            meta = self.metadata(ref)
            if meta["user_id"] != user:
                raise PermissionError("不能使用其他用户的草稿媒体")
            variants = ["poster", "play"]
            if meta.get("original"):
                variants.append("original")
            if any(not self.complete_file(ref, v, meta) for v in variants):
                raise ValueError("媒体文件缺失，请重新上传")

    def path(self, ref):
        return self.file(ref, ".jpg")

    def variant(self, ref, variant):
        if variant == "original":
            return self.file(ref, ".source")
        if variant == "play" and self.metadata(ref)["kind"] == "video":
            return self.file(ref, ".mp4")
        if variant in ("play", "poster"):
            return self.path(ref)
        raise ValueError("无效媒体版本")

    def operation(self, user, digest):
        for sidecar in self.root.glob("*.json"):
            try:
                meta = self.metadata(sidecar.stem)
            except ValueError:
                continue
            if meta.get("user_id") == user and meta.get("operation") == digest:
                return sidecar.stem
        return None

    def prepare(self, raw):
        if self.inspect_source is not None:
            self.inspect_source(raw)
        report = verify_source(raw)
        poster, clip, source = video(raw) if raw[4:8] == b"ftyp" else photo(raw)
        source["sha256"] = report["sha256"]
        return PreparedMedia(raw, poster, clip, source, report)

    def save(self, raw, user, operation=None):
        """Commit a prepared upload; direct storage callers may still pass raw bytes."""
        prepared = raw if isinstance(raw, PreparedMedia) else self.prepare(raw)
        raw, poster, clip = prepared.raw, prepared.poster, prepared.clip
        ref = secrets.token_hex(16)
        meta = {
            "user_id": user,
            "created": time.time(),
            "source": prepared.source,
            "provenance": prepared.provenance,
            "original": True,
            "sizes": {
                "original": len(raw),
                "poster": len(poster),
                "play": len(clip or poster),
            },
            "kind": "video" if clip else "image",
        }
        if operation:
            meta["operation"] = operation
        # Write the sidecar first so interrupted writes can be discovered during reconciliation.
        files = {
            ".json.partial": json.dumps(meta).encode(),
            ".source": raw,
            ".jpg": poster,
        }
        if clip:
            files[".mp4"] = clip
        try:
            for ext, data in files.items():
                with os.fdopen(
                    os.open(
                        self.file(ref, ext), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600
                    ),
                    "wb",
                ) as f:
                    f.write(data)
                if ext == ".json.partial":
                    self.file(ref, ext).replace(self.file(ref, ".json"))
        except OSError:
            self.remove(ref)
            raise
        return ref

    def remove(self, ref):
        for ext in (".source", ".mp4", ".jpg", ".json", ".json.partial"):
            self.file(ref, ext).unlink(missing_ok=True)
