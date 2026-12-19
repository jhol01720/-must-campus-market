"""Count committed campus wanted responses by how their item was listed."""

import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path


def response_stats(database: Path) -> dict[str, int]:
    # A 0x73 receipt contains the post ID followed by the originally supplied
    # item ID. Zero in the latter field means the seller published with a photo.
    with closing(
        sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        existing, published = db.execute(
            """WITH responses AS (
                   SELECT DISTINCT substr(result, 5, 4) AS response_id,
                          substr(payload, 5, 4) = zeroblob(4) AS new_item
                   FROM wanted_receipt WHERE kind = 0x73
               )
               SELECT count(*) FILTER (WHERE NOT new_item),
                      count(*) FILTER (WHERE new_item)
               FROM responses"""
        ).fetchone()
    return {
        "existing_item": existing,
        "published_with_response": published,
        "total": existing + published,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "database", type=Path, help="Path to the campus SQLite database"
    )
    args = parser.parse_args()
    try:
        print(json.dumps(response_stats(args.database)))
    except sqlite3.Error as error:
        parser.exit(1, f"Cannot read wanted response statistics: {error}\n")
