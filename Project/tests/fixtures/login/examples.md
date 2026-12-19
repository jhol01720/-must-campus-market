# Check a login frame

Compare the header length first, then the padding at the ends of the username and password. Each pair of hex digits is one byte. Spaces and line breaks are for readability. I use `demo_seller` and `demo123` as wire fixtures only. For the market itself, see the [test accounts](../../../README.md).

| Scenario | Setup | Request | Response | Expected result |
|---|---|---|---|---|
| success | Fresh connection, user offline, next session 1001 | `login_request` | `login_success` | Session established |
| wrong_password | Fresh connection, password on file is demo123 | `login_wrong_password` | `login_invalid_credentials` | 1004, no login |
| duplicate_login | Second connection, user already online | `login_request` | `login_duplicate` | 1003, original session remains |
| invalid_padding | Fresh connection, nonzero final username pad | `login_bad_padding` | `login_invalid_message` | 1001, no session |

## Valid request

`login_request`. Request 42 (2A) carries 48 bytes (30 hex). The username takes 16 and the password 32. With the header the frame is 64 bytes. Send the trailing zeros.

<!-- vector:login_request -->
```hex
4D 43 4D 31 01 01 00 00 00 00 00 2A 00 00 00 30
64 65 6D 6F 5F 73 65 6C 6C 65 72 00 00 00 00 00
64 65 6D 6F 31 32 33 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
```

## Successful reply

`login_success`. LOGIN retains its type with flags 0001. The eight payload bytes hold session 1001 (000003E9) and user 1. Total length is 24 bytes. The session number is independent of error code 1001.

<!-- vector:login_success -->
```hex
4D 43 4D 31 01 01 00 01 00 00 00 2A 00 00 00 08
00 00 03 E9 00 00 00 01
```

## Wrong password

`login_wrong_password`. The string wrongpw is syntactically valid. A separate connection lets the example reuse request number 42.

<!-- vector:login_wrong_password -->
```hex
4D 43 4D 31 01 01 00 00 00 00 00 2A 00 00 00 30
64 65 6D 6F 5F 73 65 6C 6C 65 72 00 00 00 00 00
77 72 6F 6E 67 70 77 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
```

## Invalid credentials

`login_invalid_credentials`. ERROR_RESPONSE has type 7F, flags 0003 and status 1004 (03EC). The original type is 01. The text takes 19 bytes, the payload 23 and the frame 39. An unknown account gets the same error.

<!-- vector:login_invalid_credentials -->
```hex
4D 43 4D 31 01 7F 00 03 00 00 00 2A 00 00 00 17
03 EC 01 13 69 6E 76 61 6C 69 64 20 63 72 65 64
65 6E 74 69 61 6C 73
```

## Already online

`login_duplicate`. The second connection receives 1003 (03EB). The text “duplicate login” takes 15 bytes. Payload length is 19 and frame length is 35. The existing session stays active.

<!-- vector:login_duplicate -->
```hex
4D 43 4D 31 01 7F 00 03 00 00 00 2A 00 00 00 13
03 EB 01 0F 64 75 70 6C 69 63 61 74 65 20 6C 6F
67 69 6E
```

## Bad padding

`login_bad_padding`. Byte 31, the last byte of student_id, contains 58 hex after the first zero. The length is valid but the padding is invalid.

<!-- vector:login_bad_padding -->
```hex
4D 43 4D 31 01 01 00 00 00 00 00 2A 00 00 00 30
64 65 6D 6F 5F 73 65 6C 6C 65 72 00 00 00 00 58
64 65 6D 6F 31 32 33 00 00 00 00 00 00 00 00 00
00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
```

## Invalid message

`login_invalid_message`. Status 1001 (03E9) carries 21 text bytes. The payload is 25 bytes and the frame is 41 bytes. This example keeps the connection open and unauthenticated.

<!-- vector:login_invalid_message -->
```hex
4D 43 4D 31 01 7F 00 03 00 00 00 2A 00 00 00 19
03 E9 01 15 69 6E 76 61 6C 69 64 20 6C 6F 67 69
6E 20 70 61 79 6C 6F 61 64
```

## Compare the fields

Encode a request and read the fields at offsets 0, 4, 5, 6, 8 and 12. Check the two unsigned 32-bit values in the success frame, then the status and text length in the error frame. Compare the complete bytes against the [fixtures](vectors.json) and the [public header](../../../include/protocol.h).

```sh
python3 scripts/check_login_contract.py
```

The script checks lengths, fields, error strings, padding, document examples and C11 header constants offline. Use `make test-protocol` for codec implementations and `make test` for sessions, fragmentation and multiple frames per read.
