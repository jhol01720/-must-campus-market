"""Read the actual per-order state in a campus SQLite snapshot for M02."""

import json
import sqlite3
import struct
import sys
from contextlib import closing
from pathlib import Path

from transaction_support import RESERVED, decode_record


def active_reservations(database, item_id):
    with closing(
        sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        (core,) = db.execute("SELECT body FROM core WHERE id=1").fetchone()
    if core[:4] != b"MCMS" or core[7] != 48:
        raise ValueError("unexpected campus snapshot header")
    length, items, offers, trades = struct.unpack_from("!4I", core, 8)
    (extension,) = struct.unpack_from("!I", core, 40)
    offset = 48 + items * 336 + offers * 24
    if len(core) != length or offset + trades * 28 + extension != length:
        raise ValueError("inconsistent campus snapshot sizes")
    rows = []
    for index in range(trades):
        at = offset + index * 28
        trade = decode_record("trades", core[at : at + 28])
        if trade.item_id == item_id and trade.state == RESERVED:
            rows.append(trade._asdict())
    return rows


if __name__ == "__main__":
    print(json.dumps(active_reservations(sys.argv[1], int(sys.argv[2]))))
