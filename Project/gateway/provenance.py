"""Verify only the uploaded asset with a local C2PA CLI and an explicit trust root."""

import hashlib
import json
import os
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import shutil
import ssl
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
DEMO_ROOT = Path(__file__).parent / "trust/classroom-root.pem"
DEMO_FINGERPRINT = "461f99085f76f860b9504992306530bdbe7537914aec44f58354e25569b3b247"
POLICY = "mcm-offline-v1"
VERSION = "c2patool 0.27.23"
BINDINGS = {
    "assertion.dataHash.match",
    "assertion.bmffHash.match",
    "assertion.boxesHash.match",
}
ACTIONS = {
    "c2pa.created": "创建",
    "c2pa.edited": "编辑",
    "c2pa.placed": "合成叠加",
    "c2pa.cropped": "裁切",
    "c2pa.resized": "调整尺寸",
    "c2pa.filtered": "滤镜处理",
}
DIGITAL = {
    "trainedAlgorithmicMedia": "由训练模型生成",
    "compositeWithTrainedAlgorithmicMedia": "含模型生成的合成内容",
    "digitalCapture": "数码采集",
    "digitalArt": "数字艺术",
}


class SourceConflict(ValueError):
    """The upload's trusted source statement rules out an actual-photo claim."""


def trusted_generation(report, sha256):
    if not sha256 or not report or report.get("state") != "trusted":
        return False
    if report.get("sha256") != sha256 or report.get("demo_trust") is not False:
        return False
    # A mixed trust store may still have used the demonstration key.
    roots = report.get("roots_sha256") or []
    if not roots or DEMO_FINGERPRINT in roots or report.get("failures"):
        return False
    return any(
        f"{DIGITAL[term]}（{term}）" in report.get("claims", [])
        for term in ("trainedAlgorithmicMedia", "compositeWithTrainedAlgorithmicMedia")
    )


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run_tool(args, folder):
    # Do not inherit user-specific trust, TSA or proxy environment overrides.
    return subprocess.run(
        args,
        cwd=folder,
        env={"PATH": os.defpath},
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=10,
        check=False,
    )


@lru_cache(maxsize=4)
def tool_identity(binary, size, modified):
    version = run_tool([binary, "--version"], binary.parent)
    if version.returncode or version.stdout.decode().strip() != VERSION:
        raise ValueError("验签工具版本与固定版本不符")
    with binary.open("rb") as executable:
        return VERSION, hashlib.file_digest(executable, "sha256").hexdigest()


def action_claims(manifest):
    claims = []
    for assertion in manifest.get("assertions", []):
        if assertion.get("label") not in {"c2pa.actions", "c2pa.actions.v2"}:
            continue
        for item in assertion["data"]["actions"]:
            action = item.get("action", "")
            source = item.get("digitalSourceType", "")
            if action:
                claims.append(f"{ACTIONS.get(action, '操作')}（{action[:128]}）")
            if source:
                namespace, _, term = source.rpartition("/")
                known = namespace in (
                    "http://cv.iptc.org/newscodes/digitalsourcetype",
                    "https://cv.iptc.org/newscodes/digitalsourcetype",
                )
                label = (
                    DIGITAL.get(term, "数字来源类型") if known else "签发者所列来源类型"
                )
                claims.append(f"{label}（{term if known else source[:256]}）")
    return list(dict.fromkeys(claims))


def read_result(raw):
    report = json.loads(raw)
    manifest = report["manifests"][report["active_manifest"]]
    validation = report["validation_results"]["activeManifest"]
    successes = {v["code"] for v in validation["success"]}
    failures = sorted({v["code"] for v in validation["failure"]})
    # Current media claims require both cryptographic signature and file binding.
    validated = "claimSignature.validated" in successes and bool(BINDINGS & successes)
    status = report["validation_state"]
    if (
        validated
        and not failures
        and status == "Trusted"
        and "signingCredential.trusted" in successes
    ):
        state = "trusted"
    elif (
        validated and failures == ["signingCredential.untrusted"] and status == "Valid"
    ):
        state = "untrusted"
    elif status == "Invalid" or failures:
        state = "invalid"
    else:
        raise ValueError("工具未能确认原件签名及内容绑定")
    signature = manifest.get("signature_info") or {}
    return {
        "state": state,
        "signer": signature.get("common_name", ""),
        "issuer": signature.get("issuer", ""),
        "claims": action_claims(manifest) if state in {"trusted", "untrusted"} else [],
        "failures": failures,
        "active_manifest": report["active_manifest"],
    }


def verify_source(raw: bytes) -> dict:
    start = time.monotonic()
    result = {
        "state": "failed",
        "claims": [],
        "sha256": digest(raw),
        "policy": POLICY,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "expected_tool": VERSION,
        "tool": None,
        "trust_sha256": None,
        "tool_sha256": None,
    }
    configured = Path(os.environ.get("MCM_C2PA_ROOT", DEMO_ROOT))
    try:
        anchor = configured.read_text("ascii")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cadata=anchor)
        roots = sorted(digest(cert) for cert in context.get_ca_certs(binary_form=True))
        if not roots or anchor.count("-----BEGIN CERTIFICATE-----") != len(roots):
            raise ValueError("信任配置需要有效且不重复的 CA 根证书")
    except (OSError, ValueError):
        return {
            **result,
            "reason": "C2PA 信任配置缺失或证书无法读取",
            "elapsed_ms": round((time.monotonic() - start) * 1000),
        }
    settings = {
        "version": 1,
        "trust": {"trust_anchors": anchor},
        "verify": {
            "verify_trust": True,
            "remote_manifest_fetch": False,
            "ocsp_fetch": False,
        },
    }
    config = json.dumps(settings, sort_keys=True).encode()
    result.update(
        trust_sha256=digest(config),
        root_sha256=roots[0] if len(roots) == 1 else None,
        roots_sha256=roots,
        demo_trust=roots == [DEMO_FINGERPRINT],
    )
    bundled = ROOT / ".tools/c2patool/c2patool"
    binary = Path(
        os.environ.get("MCM_C2PATOOL")
        or (bundled if bundled.is_file() else (shutil.which("c2patool") or bundled))
    ).resolve()
    try:
        stat = binary.stat()
        result["tool"], result["tool_sha256"] = tool_identity(
            binary, stat.st_size, stat.st_mtime_ns
        )
        if raw[4:8] == b"ftyp":
            ext = "mp4"
        elif raw.startswith(b"\x89PNG"):
            ext = "png"
        elif raw[:4] == b"RIFF":
            ext = "webp"
        else:
            ext = "jpg"
        with tempfile.TemporaryDirectory(prefix="mcm-origin-") as private:
            folder = Path(private)
            asset = folder / f"original.{ext}"
            asset.write_bytes(raw)
            path = folder / "settings.json"
            path.write_bytes(config)
            run = run_tool([binary, asset, "--settings", path], folder)
        result["report_sha256"] = digest(run.stdout or run.stderr)
        if run.returncode == 1 and run.stderr.strip() == b"Error: No claim found":
            result["state"] = "absent"
        elif run.returncode:
            result["reason"] = f"验签工具执行失败（退出码 {run.returncode}）"
        else:
            result.update(read_result(run.stdout))
    except FileNotFoundError:
        result["reason"] = "本机缺少 c2patool 验签工具"
    except subprocess.TimeoutExpired:
        result["reason"] = "原件验签超时"
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        result["reason"] = "验签工具版本、配置或输出无法校验"
    result["elapsed_ms"] = round((time.monotonic() - start) * 1000)
    return result
