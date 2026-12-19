"""Create an isolated classroom trust root and signed, playable samples."""

import argparse
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "tests/results/media/source"


def issue_samples(output):
    output.mkdir(parents=True, exist_ok=True)
    if any(
        (output / name).exists() for name in ("root.pem", "signed.jpg", "signed.mp4")
    ):
        raise SystemExit(
            "Choose a new directory to keep earlier evidence reproducible."
        )
    tool = Path(
        os.environ.get("MCM_C2PATOOL", ROOT / ".tools/c2patool/c2patool")
    ).resolve()
    with TemporaryDirectory() as private:
        workspace = Path(private)

        def run(*args):
            subprocess.run(args, cwd=workspace, check=True, stdout=subprocess.DEVNULL)

        def make_ca(name):
            run(
                "openssl",
                "req",
                "-new",
                "-x509",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:P-256",
                "-nodes",
                "-days",
                "3650",
                "-subj",
                f"/CN=MCM Classroom {name} CA/O=MUST Campus Market Demo",
                "-addext",
                "basicConstraints=critical,CA:TRUE",
                "-addext",
                "keyUsage=critical,keyCertSign,cRLSign",
                "-keyout",
                f"{name}.key",
                "-out",
                f"{name}.pem",
            )
            (output / f"{name}.pem").write_bytes(
                (workspace / f"{name}.pem").read_bytes()
            )

        make_ca("root")
        make_ca("other")
        run(
            "openssl",
            "req",
            "-new",
            "-newkey",
            "ec",
            "-pkeyopt",
            "ec_paramgen_curve:P-256",
            "-nodes",
            "-subj",
            "/CN=Media Classroom Editor/O=MUST Campus Market Demo",
            "-keyout",
            "editor.key",
            "-out",
            "editor.csr",
        )
        (workspace / "usage").write_text(
            "basicConstraints=critical,CA:FALSE\n"
            "keyUsage=critical,digitalSignature\nextendedKeyUsage=emailProtection\n"
            "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n"
        )
        run(
            "openssl",
            "x509",
            "-req",
            "-in",
            "editor.csr",
            "-CA",
            "root.pem",
            "-CAkey",
            "root.key",
            "-CAcreateserial",
            "-days",
            "365",
            "-extfile",
            "usage",
            "-out",
            "editor.pem",
        )
        (workspace / "chain.pem").write_bytes(
            (workspace / "editor.pem").read_bytes()
            + (workspace / "root.pem").read_bytes()
        )
        manifest = {
            "claim_version": 2,
            "alg": "es256",
            "sign_cert": "chain.pem",
            "private_key": "editor.key",
            "claim_generator_info": [{"name": "MCM Classroom Editor", "version": "1"}],
            "assertions": [
                {
                    "label": "c2pa.actions.v2",
                    "data": {
                        "actions": [
                            {
                                "action": "c2pa.created",
                                "digitalSourceType": "http://cv.iptc.org/newscodes/digitalsourcetype/digitalArt",
                            },
                            {"action": "c2pa.edited"},
                        ]
                    },
                }
            ],
        }
        (workspace / "manifest.json").write_text(json.dumps(manifest))
        for ext in ("jpg", "mp4"):
            source = ROOT / f"tests/enhanced/fixtures/ssd-256.{ext}"
            signed = output / f"signed.{ext}"
            run(str(tool), str(source), "-m", "manifest.json", "-o", str(signed))
        # Change JPEG pixels by adjusting an original quantization table outside its manifest.
        from PIL import Image

        data = bytearray((output / "signed.jpg").read_bytes())
        offset = 2
        while data[offset : offset + 2] != b"\xff\xdb":
            size = int.from_bytes(data[offset + 2 : offset + 4], "big")
            if size < 2:
                raise ValueError("Missing JPEG quantization table")
            offset += 2 + size
        data[offset + 5] = (data[offset + 5] % 254) + 1
        damaged = output / "tampered.jpg"
        damaged.write_bytes(data)
        with Image.open(damaged) as im:
            im.load()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT)
    issue_samples(parser.parse_args().out.resolve())
