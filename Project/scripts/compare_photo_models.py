"""Offline single-image experiment. Load pinned tensor data only, no third-party repo imports."""

from pathlib import Path
import argparse
import hashlib
import json
import sys
import time
import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image, ImageOps
from torchvision import transforms, models

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gateway.media_detection import analyze, load_predictor, model_directory  # noqa: E402
from gateway.media_generation import load_generation  # noqa: E402

WEIGHTS = {
    "iapl-sd14.pth": "4f86a1e3e93bfa8c0cf1099413f872dccd34b6ec3f26dec2162bcf2430552018",
    "npr-NPR.pth": "3939297e9399e0b992f87211610769d87d899de50d56da0204d6cbda2d483a53",
}


def weights(directory, name):
    path = directory / name
    with path.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != WEIGHTS[name]:
            raise ValueError(name)
    with torch.serialization.safe_globals([argparse.Namespace]):
        return torch.load(path, weights_only=True, map_location="cpu", mmap=True)[
            "model"
        ]


def npr(directory):
    """NPR, two ResNet stages, local fixed 256-pixel square batch protocol."""
    net = models.resnet50(weights=None)
    del net.layer3, net.layer4, net.fc
    net.conv1 = torch.nn.Conv2d(3, 64, 3, 2, 1, bias=False)
    net.fc1 = torch.nn.Linear(512, 1)
    net.load_state_dict({k.removeprefix("module."):v for k,v in weights(directory, "npr-NPR.pth").items()}, strict=True)
    net.eval()
    transform = transforms.Compose(
        [
            transforms.Resize((256, 256)),
            transforms.ToTensor(),
            transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
        ]
    )

    def predict(image):
        x = transform(image).unsqueeze(0)
        residual = x - F.interpolate(
            F.interpolate(x, scale_factor=0.5), scale_factor=2.0
        )
        features = net.maxpool(net.relu(net.bn1(net.conv1(residual * (2 / 3)))))
        return (
            net.fc1(net.avgpool(net.layer2(net.layer1(features))).flatten(1))
            .sigmoid()
            .item()
        )

    return predict


def condition(x, w):
    """Encode the smoothest and most textured patches for the two prompt tokens."""
    tiles = F.unfold(x, 32, stride=16).transpose(1, 2).reshape(-1, 3, 32, 32)
    dct = w["_DCT_patch"]
    coeff = dct @ tiles @ dct.T
    magnitude = (1 + coeff.abs()).log()
    score = 0.0
    for i in range(6):
        k = f"grade_filters.{i}."
        score = score + 2**i * (magnitude * w[k + "base"] / w[k + "ft_num"]).sum(
            (1, 2, 3)
        )
    order = score.argsort()
    pair = dct.T @ (coeff[order[[0, -1]]] * w["level_filters.0.base"]) @ dct
    hpf = F.conv2d(pair, w["hpf.hpf.weight"], padding=2)

    def branch(x, name, gain):
        for stage in [0, 2, 4, 6]:
            if stage:
                x = F.max_pool2d(x, 3, 2, 1)
            base = f"model_{name}.conv{stage}0."

            def block(x, conv, bn, pad):
                c = base + conv + "."
                b = base + bn + "."
                y = F.conv2d(x, w[c + "weight"], w[c + "bias"], padding=pad)
                return F.batch_norm(
                    y,
                    w[b + "running_mean"],
                    w[b + "running_var"],
                    w[b + "weight"],
                    w[b + "bias"],
                )

            y = block(x, "conv", "bn", 1).relu()
            x = (
                block(y, "conv2", "bn2", 1) + block(x, "conv1x1.0", "conv1x1.1", 0)
            ).relu()
        return x.mean((2, 3)) * w[gain]

    return torch.cat(
        [branch(hpf[:1], "min", "gamma"), branch(hpf[1:], "max", "gamma_2")]
    )


def iapl(directory):
    """IAPL SD1.4, one GenImage test view, no test-time updates. Batch size one."""
    state = weights(directory, "iapl-sd14.pth")

    def section(prefix):
        return {k[len(prefix) :]: v for k, v in state.items() if k.startswith(prefix)}

    w = section("image_encoder.")
    ctx = section("conditional_ctx.")
    blocks = [section(f"image_encoder.transformer.resblocks.{i}.") for i in range(24)]

    def norm(x, p, k):
        return F.layer_norm(x, (1024,), p[k + ".weight"], p[k + ".bias"])

    def fc(x, p, k):
        return F.linear(x, p[k + ".weight"], p[k + ".bias"])

    transform = transforms.Compose(
        [
            transforms.CenterCrop(224),
            transforms.ToTensor(),
            transforms.Normalize([0.481, 0.458, 0.408], [0.269, 0.261, 0.276]),
        ]
    )

    def predict(image):
        if min(image.size) < 224:
            import math

            image = Image.fromarray(
                np.tile(
                    np.asarray(image),
                    (math.ceil(224 / image.height), math.ceil(224 / image.width), 1),
                )
            )
        x = transform(image).unsqueeze(0)
        prompts = state["prompt_learner.ctx"] + condition(x, ctx)
        grid = F.conv2d(x, w["conv1.weight"], stride=14).flatten(2)[0].T
        visual = (
            torch.cat([w["class_embedding"][None], grid]) + w["positional_embedding"]
        )
        tokens = norm(torch.cat([visual, prompts]), w, "ln_pre")[:, None]
        for i, b in enumerate(blocks):
            if "gamma" in b:
                deep = state[f"prompt_learner.compound_prompts_vision.{i - 1}"]
                tokens = torch.cat(
                    [tokens[:-2], (deep + b["gamma"] * tokens[-2:, 0])[:, None]]
                )
            z = norm(tokens, b, "ln_1")
            attention = F.multi_head_attention_forward(
                z,
                z,
                z,
                1024,
                16,
                b["attn.in_proj_weight"],
                b["attn.in_proj_bias"],
                None,
                None,
                False,
                0.0,
                b["attn.out_proj.weight"],
                b["attn.out_proj.bias"],
                training=False,
                need_weights=False,
            )[0]
            z = tokens + attention
            inner = fc(norm(z, b, "ln_2"), b, "mlp.c_fc")
            tokens = z + fc(inner * (inner * 1.702).sigmoid(), b, "mlp.c_proj")
            if "adapter.down_proj.weight" in b:
                tokens += 0.1 * fc(
                    fc(z, b, "adapter.down_proj").relu(), b, "adapter.up_proj"
                )
        return (
            fc(norm(tokens[0], w, "ln_post") @ w["proj"], state, "fc_binary")
            .sigmoid()
            .item()
        )

    return predict


@torch.inference_mode()
def compare(directory):
    torch.set_num_threads(2)
    rows = []
    base = ROOT / "tests/results/media/detection"
    for name, group in [
        ("manifest", "samples"),
        ("revision/holdout", "holdout"),
        ("revision/generation", "generation-holdout"),
    ]:
        for item in json.loads((base / (name + ".json")).read_text())["cases"]:
            if item["kind"] != "image":
                continue
            path = model_directory() / group / item["file"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != item["sha256"]:
                raise ValueError(path)
            category = item.get("category") or {
                "sdxl.png": "generated",
                "lamp-edited.jpg": "edit",
            }.get(item["file"], "control")
            rows.append(
                dict(
                    group=group,
                    file=item["file"],
                    category=category,
                    positive=item["positive"],
                    sha256=item["sha256"],
                )
            )
    for key, make in [("iapl", iapl), ("npr", npr), ("v2", None)]:
        if make:
            predict = make(directory)
        else:
            predict = load_predictor()
            swin = load_generation(model_directory())
        for r in rows:
            path = model_directory() / r["group"] / r["file"]
            start = time.perf_counter()
            if make:
                with Image.open(path) as im:
                    r[key] = predict(ImageOps.exif_transpose(im).convert("RGB"))
            else:
                result = analyze(path, "image", predict, 0.5, "v3", swin)
                r.update(
                    ufd=result["score"],
                    copy=bool(result["signals"]),
                    swin=result["diffusion_score"],
                )
                r["v2"] = r["copy"] or r["ufd"] >= 0.5
                r["v3"] = result["state"] == "positive"
            r[key + "_ms"] = round((time.perf_counter() - start) * 1000)
        print(key, "ok", len(rows), file=sys.stderr)
        del predict
    return {"weights": WEIGHTS, "images": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--weights", type=Path, default=ROOT / ".tools/eval-20261218")
    print(json.dumps(compare(parser.parse_args().weights), indent=2, allow_nan=False))
