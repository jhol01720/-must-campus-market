"""Offline Swin inference for the classroom diffusion-generator comparison."""

import hashlib
import math

MODEL = {
    "name": "Organika/sdxl-detector",
    "revision": "b37fede8562cb72b89ec201c0987f96ba21b518a",
    "sha256": "966487e0b8e43d35c803e7e6b794fb7164b1d9e23329388773a55f2b2bd4d1e4",
    "onnxruntime": "1.22.1",
    "threshold": 0.95,
    "minimum_video_votes": 2,
    "preprocessing": "RGB bicubic 224x224, rescale 1/255, ImageNet mean/std, softmax label 0 artificial",
    "license": "CC-BY-NC-3.0",
}


def artificial_score(logits):
    first, second = map(float, logits)
    if not all(map(math.isfinite, (first, second))):
        raise ValueError("生成模型返回无效分数")
    maximum = max(first, second)
    a, b = math.exp(first - maximum), math.exp(second - maximum)
    return a / (a + b)


def load_generation(directory):
    import numpy as np
    import onnxruntime as ort
    from PIL import Image

    path = directory / "organika/model.onnx"
    if not path.is_file():
        raise FileNotFoundError("缺少生成检测权重 organika/model.onnx")
    with path.open("rb") as handle:
        if hashlib.file_digest(handle, "sha256").hexdigest() != MODEL["sha256"]:
            raise ValueError("生成检测权重的 SHA-256 校验失败")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(
        str(path), options, providers=["CPUExecutionProvider"]
    )
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)

    def score(image):
        rgb = image.convert("RGB").resize((224, 224), Image.Resampling.BICUBIC)
        pixels = np.asarray(rgb, dtype=np.float32) / 255
        tensor = np.ascontiguousarray(((pixels - mean) / std).transpose(2, 0, 1)[None])
        (logits,) = session.run(["logits"], {"pixel_values": tensor})
        return artificial_score(logits[0])

    return score
