#!/usr/bin/env python3
"""Check review artifacts only; no production codecs or sockets are exercised."""

import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def require(condition, message):
    if not condition:
        raise ValueError(message)


def fixed_string(field, allowed):
    zero = field.find(b"\0")
    require(zero > 0, "empty field or missing NUL")
    require(not any(field[zero:]), "nonzero padding")
    require(all(allowed(b) for b in field[:zero]), "invalid character")
    return field[:zero].decode("ascii")


def payload_fields(kind, flags, payload):
    if (kind, flags) == (1, 0):
        require(len(payload) == 48, "LOGIN request length")
        name = fixed_string(
            payload[:16],
            lambda b: 65 <= b <= 90 or 97 <= b <= 122
            or 48 <= b <= 57 or b in (45, 95),
        )
        password = fixed_string(payload[16:], lambda b: 0x21 <= b <= 0x7E)
        return {"student_id": name, "password": password}
    if (kind, flags) == (1, 1):
        require(len(payload) == 8, "LOGIN success length")
        session_id, user_id = struct.unpack("!II", payload)
        require(session_id > 0 and user_id > 0, "zero session/user ID")
        return {"session_id": session_id, "user_id": user_id}
    require((kind, flags) == (127, 3), "unknown sample type/direction")
    require(len(payload) >= 4, "short error prefix")
    status, original, size = struct.unpack("!HBB", payload[:4])
    require(len(payload) == 4 + size, "error text length")
    require(all(0x20 <= b <= 0x7E for b in payload[4:]), "error text encoding")
    return {
        "status_code": status,
        "original_type": original,
        "message": payload[4:].decode("ascii"),
    }


def check_vectors(fixture):
    examples = (ROOT / "tests/fixtures/login/examples.md").read_text(encoding="utf-8")
    rendered = dict(re.findall(
        r"<!-- vector:([a-z_]+) -->\s*```hex\s*([\s0-9A-F]+?)```", examples
    ))
    vectors = fixture["vectors"]
    require(len({v["id"] for v in vectors}) == len(vectors), "duplicate vector ID")
    require(set(rendered) == {v["id"] for v in vectors}, "document vector IDs")
    for vector in vectors:
        name = vector["id"]
        wire = bytes.fromhex(vector["hex"])
        expected = vector["expected"]
        require(len(wire) >= 16, name + ": short header")
        magic, version, kind, flags, request, length = struct.unpack("!IBBHII", wire[:16])
        require(magic == 0x4D434D31 and version == 1, name + ": magic/version")
        require(request > 0 and length <= 4096, name + ": ID/length range")
        require(len(wire) == 16 + length, name + ": total size")
        for key, value in (("message_type", kind), ("flags", flags),
                           ("request_id", request), ("payload_length", length)):
            require(value == expected[key], name + ": " + key)
        try:
            decoded = payload_fields(kind, flags, wire[16:])
        except ValueError:
            require(not expected["valid_payload"], name + ": unexpectedly invalid")
        else:
            require(expected["valid_payload"], name + ": invalid example accepted")
            require(decoded == expected["fields"], name + ": payload fields")
        require(bytes.fromhex(rendered[name]) == wire, name + ": document differs")
    by_id = {v["id"]: v["expected"] for v in vectors}
    expected_status = {"success": None, "wrong_password": 1004,
                       "duplicate_login": 1003, "invalid_padding": 1001}
    require({c["id"] for c in fixture["cases"]} == set(expected_status), "case IDs")
    for case in fixture["cases"]:
        request, reply = by_id[case["request"]], by_id[case["response"]]
        require(request["request_id"] == reply["request_id"], "case correlation")
        require(request["message_type"] == 1 and request["flags"] == 0, "request direction")
        status = expected_status[case["id"]]
        if status is None:
            require(reply["message_type"] == 1 and reply["flags"] == 1, "success direction")
            require(reply["fields"]["user_id"] == fixture["demo_account"]["user_id"], "user ID")
            require(request["fields"]["password"] == fixture["demo_account"]["password"], "seed password")
        else:
            require(reply["message_type"] == 127 and reply["flags"] == 3, "error direction")
            require(reply["fields"]["status_code"] == status, "case error code")
            require(reply["fields"]["original_type"] == request["message_type"], "original type")
    print(f"PASS: {len(vectors)} golden byte vectors, document hex, and {len(fixture['cases'])} scenario mappings")


def check_header():
    # Independent contract values, not sizeof(host struct) or native packing.
    constants = {
        "MCM_PROTOCOL_MAGIC": 0x4D434D31, "MCM_PROTOCOL_VERSION": 1,
        "MCM_TCP_PORT": 24020, "MCM_UDP_PORT": 24021,
        "MCM_HEADER_SIZE": 16, "MCM_MAX_PAYLOAD_SIZE": 4096,
        "MCM_MAX_FRAME_SIZE": 4112, "MCM_OFFSET_MAGIC": 0,
        "MCM_OFFSET_VERSION": 4, "MCM_OFFSET_MESSAGE_TYPE": 5,
        "MCM_OFFSET_FLAGS": 6, "MCM_OFFSET_REQUEST_ID": 8,
        "MCM_OFFSET_PAYLOAD_LENGTH": 12, "MCM_FLAG_RESPONSE": 1,
        "MCM_FLAG_ERROR": 2, "MCM_FLAGS_REQUEST": 0,
        "MCM_FLAGS_SUCCESS": 1, "MCM_FLAGS_FAILURE": 3,
        "MCM_STUDENT_ID_SIZE": 16, "MCM_PASSWORD_SIZE": 32,
        "MCM_STUDENT_ID_MAX_LENGTH": 15, "MCM_PASSWORD_MAX_LENGTH": 31,
        "MCM_LOGIN_REQUEST_SIZE": 48, "MCM_LOGIN_SUCCESS_SIZE": 8,
        "MCM_LOGIN_OFFSET_STUDENT_ID": 0, "MCM_LOGIN_OFFSET_PASSWORD": 16,
        "MCM_LOGIN_OFFSET_SESSION_ID": 0, "MCM_LOGIN_OFFSET_USER_ID": 4,
        "MCM_ERROR_PREFIX_SIZE": 4, "MCM_ERROR_OFFSET_STATUS": 0,
        "MCM_ERROR_OFFSET_ORIGINAL_TYPE": 2, "MCM_ERROR_OFFSET_MESSAGE_LENGTH": 3,
        "MCM_ERROR_OFFSET_MESSAGE": 4, "MCM_ERROR_TEXT_MAX_LENGTH": 255,
        "MCM_ERROR_MAX_PAYLOAD_SIZE": 259, "MCM_REQUEST_CACHE_SIZE": 32,
        "MCM_ERROR_DRAIN_TIMEOUT_MS": 2000, "MCM_MSG_LOGIN": 1,
        "MCM_MSG_ERROR_RESPONSE": 127, "MCM_STATUS_INVALID_MESSAGE": 1001,
        "MCM_STATUS_UNAUTHORIZED": 1002, "MCM_STATUS_DUPLICATE_LOGIN": 1003,
        "MCM_STATUS_INVALID_CREDENTIALS": 1004, "MCM_STATUS_ALREADY_AUTHENTICATED": 1005,
        "MCM_STATUS_REQUEST_ID_CONFLICT": 1006, "MCM_STATUS_STALE_REQUEST_ID": 1007,
        "MCM_STATUS_PAYLOAD_TOO_LARGE": 9001, "MCM_STATUS_UNSUPPORTED_VERSION": 9002,
        "MCM_STATUS_INTERNAL_ERROR": 9999,
    }
    cc = shutil.which("cc")
    require(cc is not None, "cc is required for the C11 header check")
    lines = ['#include "protocol.h"', '#include "protocol.h"']
    lines += [f'_Static_assert({name} == {value}u, "{name}");'
              for name, value in constants.items()]
    lines += [
        '_Static_assert(sizeof(((mcm_login_request *)0)->student_id) == 16u, "ID array");',
        '_Static_assert(sizeof(((mcm_login_request *)0)->password) == 32u, "password array");',
        '_Static_assert(sizeof(((mcm_error_response *)0)->message) == 256u, "host text array");',
        'int main(void) { return 0; }',
    ]
    with tempfile.TemporaryDirectory(prefix="mcm-login-contract-") as temp:
        source = Path(temp) / "check_header.c"
        source.write_text("\n".join(lines) + "\n", encoding="utf-8")
        subprocess.run([cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-pedantic",
                        "-fsyntax-only", "-I", str(ROOT / "include"), str(source)], check=True)
    print(f"PASS: C11 standalone header, include guard, {len(constants)} constants, and 3 array sizes")


def main():
    fixture = json.loads((ROOT / "tests/fixtures/login/vectors.json").read_text(encoding="utf-8"))
    require(fixture["schema_version"] == 1, "unsupported fixture schema")
    check_vectors(fixture)
    check_header()
    print("Scope: review artifacts only; no login, codec implementation, or network tests run.")


if __name__ == "__main__":
    main()
