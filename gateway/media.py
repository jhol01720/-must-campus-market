"""Pillow validates uploads; opaque refs link files to authoritative C records."""

import io
import json
import os
import re
import secrets
import time
import warnings
from pathlib import Path
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 20_000_000
REF = re.compile(r"^[a-f0-9]{32}$")


class MediaStore:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)

    def metadata(self, ref):
        if not REF.fullmatch(ref):
            raise ValueError("无效图片引用")
        try:
            return json.loads((self.root / f"{ref}.json").read_text())
        except (OSError, json.JSONDecodeError):
            raise ValueError("图片不存在") from None

    def owned(self, refs, user):
        if len(refs) > 3 or len(set(refs)) != len(refs):
            raise ValueError("最多三张不同照片")
        for ref in refs:
            if self.metadata(ref)["user_id"] != user:
                raise PermissionError("不能使用其他用户的草稿图片")
            if not self.path(ref).is_file():
                raise ValueError("图片文件缺失，请重新上传")

    def path(self, ref):
        if not REF.fullmatch(ref):
            raise ValueError("无效图片引用")
        return self.root / f"{ref}.jpg"

    def save(self, raw, user):
        if not raw or len(raw) > MAX_BYTES:
            raise ValueError("每张图片不能超过 5 MB")
        # Bound decoded pixels before loading; re-encode to remove metadata/extra payloads.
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
                    image = ImageOps.exif_transpose(image).convert("RGB")
                    image.thumbnail((1600, 1600))
                    output = io.BytesIO()
                    image.save(output, "JPEG", quality=88)
        except (
            UnidentifiedImageError,
            OSError,
            Image.DecompressionBombError,
            Image.DecompressionBombWarning,
        ):
            raise ValueError("图片无法读取，请换一张照片") from None
        ref = secrets.token_hex(16)
        path = self.path(ref)
        with path.open("xb") as file:
            file.write(output.getvalue())
        os.chmod(path, 0o600)
        meta = self.root / f"{ref}.json"
        meta.write_text(json.dumps({"user_id": user, "created": time.time()}))
        os.chmod(meta, 0o600)
        return ref

    def remove(self, ref):
        self.path(ref).unlink(missing_ok=True)
        (self.root / f"{ref}.json").unlink(missing_ok=True)
