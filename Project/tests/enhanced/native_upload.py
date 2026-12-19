"""Native test setup mirrors gateway validation and C registration of a real JPEG."""

from pathlib import Path

from gateway.media import MediaStore
from gateway.media_service import REGISTER, issue_ticket

FIXTURE = Path(__file__).parent / "fixtures" / "book.jpg"


def validated_upload(database, owner):
    database = Path(database)
    ref = MediaStore(database.parent / "media").save(FIXTURE.read_bytes(), owner)
    return ref.encode() + bytes(1), issue_ticket(database, REGISTER, ref, owner)


def upload_ref(db, peer):
    database = db.execute("PRAGMA database_list").fetchone()[2]
    ref, ticket = validated_upload(database, peer.user_id)
    peer.call(REGISTER, ticket)
    return ref


async def async_upload_ref(database, peer):
    ref, ticket = validated_upload(database, peer.user_id)
    await peer.call(REGISTER, ticket)
    return ref
