"""Local gateway proof of byte validation and storage maintenance, redeemed by C."""

import asyncio
import logging
import secrets
import sqlite3
import time
from contextlib import closing

from .media import REF
from .protocol import MarketError, Peer

COLLECT, REGISTER = 0x85, 0x86
RETENTION = 86400


def connection(database, mode):
    db = sqlite3.connect(database.as_uri() + "?mode=" + mode, uri=True, timeout=2)
    db.execute("PRAGMA foreign_keys=ON")
    return db


def issue_ticket(database, kind, ref, owner, media_meta=None):
    token = secrets.token_bytes(16)
    with closing(connection(database, "rw")) as db, db:
        db.execute("DELETE FROM media_ticket WHERE expires<=unixepoch()")
        db.execute(
            "INSERT INTO media_ticket VALUES(?,?,?,?,unixepoch()+60)",
            (token, kind, ref, owner),
        )
        if media_meta is not None and kind == REGISTER:
            source = media_meta["source"]
            duration = int(source["duration"] * 1000) if media_meta["kind"] == "video" else 0
            db.execute("INSERT INTO media_characteristics_ticket VALUES(?,?,?)",
                       (token,source["sha256"],duration))
    return token


def recorded_owner(database, ref):
    with closing(connection(database, "ro")) as db:
        row = db.execute("SELECT owner FROM media_asset WHERE ref=?", (ref,)).fetchone()
        return row[0] if row else None


def expired_assets(media, database):
    now = time.time()
    # Fresh variants of an interrupted operation get a full grace period.
    disk = {}
    for f in media.root.iterdir():
        ref, _, suffix = f.name.partition(".")
        if not REF.fullmatch(ref) or suffix not in (
            "jpg",
            "mp4",
            "source",
            "json",
            "json.partial",
        ):
            continue
        try:
            disk[ref] = max(disk.get(ref, 0), f.stat().st_mtime)
        except FileNotFoundError:
            continue
    old = {ref for ref, last in disk.items() if now - last >= RETENTION}
    with closing(connection(database, "ro")) as db:
        for (ref,) in db.execute(
            "SELECT v.ref FROM media_birth v JOIN media_asset a ON v.ref=a.ref "
            "WHERE a.item IS NULL AND v.created<=unixepoch()-? AND NOT EXISTS "
            "(SELECT 1 FROM message_media m WHERE m.ref=v.ref) AND NOT EXISTS "
            "(SELECT 1 FROM incident_media e WHERE e.ref=v.ref)",
            (RETENTION,),
        ):
            if ref not in disk or ref in old:
                old.add(ref)
    return sorted(old)


async def sweep(media, database, host, port, lock):
    async with lock:
        refs = await asyncio.to_thread(expired_assets, media, database)
        if not refs:
            return
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
        peer = Peer(reader, writer)
        try:
            for ref in refs:
                token = await asyncio.to_thread(issue_ticket, database, COLLECT, ref, 0)
                result = await peer.call(COLLECT, token)
                if result == b"\x01":
                    media.remove(ref)
                elif result != b"\x00":
                    raise ValueError("媒体回收回执无效")
        finally:
            await peer.close()


async def maintenance(media, database, host, port, lock):
    while True:
        try:
            await sweep(media, database, host, port, lock)
        except (sqlite3.Error, OSError, ValueError, MarketError) as error:
            logging.getLogger(__name__).warning(
                "Media reconciliation deferred: %s", type(error).__name__
            )
        await asyncio.sleep(900)
