"""Loopback-only demo factory. Never selected by a request or the regular gateway."""

import os
import sqlite3
from contextlib import asynccontextmanager, closing
from pathlib import Path

import httpx

from .app import ROOT, create_app
from .identity import StudentIdentity


class ClassroomIdentity(StudentIdentity):
    test_mode = True

    def __init__(self, database):
        # issue() returns the classroom-only inbox entry to the requesting form.
        super().__init__(database, deliver=lambda *_: None)


PRODUCTS = {
    "A": (
        "book",
        "课程教材",
        "有少量铅笔笔记，书页完整。",
        "book",
        "macau_campus",
        4000,
    ),
    "B": (
        "lamp",
        "宿舍阅读灯",
        "可调节灯头，适合放在书桌上。",
        "electric",
        "zhuhai",
        3200,
    ),
    "C": (
        "mug",
        "陶瓷咖啡杯",
        "杯子配同色杯碟，可在校园内面交。",
        "daily",
        "macau_campus",
        1500,
    ),
}


async def seed(app, database):
    # Exercise the same registration, photo upload and publication paths as students.
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://127.0.0.1/api/",
        headers={"X-MCM-Client": "web"},
    ) as client:

        async def post(path, **kwargs):
            response = await client.post(path, **kwargs)
            response.raise_for_status()
            return response.json()

        for suffix in "ABCDEZ":
            name = "stu" + suffix
            challenge = await post(
                "auth/challenges",
                json={
                    "email": f"test.{name}@student.must.edu.mo",
                    "username": name,
                    "purpose": "register",
                },
            )
            await post(
                "auth/verify",
                json={
                    "purpose": "register",
                    "challenge_id": challenge["challenge_id"],
                    "code": challenge["test_code"],
                    "password": "Campus2026!",
                },
            )
            if suffix in PRODUCTS:
                image, title, description, category, city, price = PRODUCTS[suffix]
                photo = ROOT / "tests/enhanced/fixtures" / (image + ".jpg")
                upload = await post(
                    "images",
                    files={"file": (photo.name, photo.read_bytes(), "image/jpeg")},
                )
                await post(
                    "items",
                    json={
                        "title": title,
                        "description": description,
                        "category": category,
                        "city": city,
                        "price_cents": price,
                        "images": [upload["ref"]],
                        # Classroom examples are not evidence of a student's ownership.
                        "declarations": {upload["ref"]: "illustration"},
                    },
                    headers={"X-Operation-Id": "classroom-" + suffix},
                )
            await post("logout")
    # Internal provisioning shouldn't consume a student's first send.
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("DELETE FROM mail_rate")


def create_classroom():
    data = ROOT / "data/runtime/classroom"
    database = data / "campus.sqlite3"
    if (
        not (data / ".classroom").is_file()
        or data.is_symlink()
        or database.is_symlink()
        or Path(os.environ["MCM_CAMPUS_DB"]).resolve() != database.resolve()
        or Path(os.environ["MCM_MEDIA_DIR"]).resolve() != data.resolve() / "media"
    ):
        raise RuntimeError("请使用独立的测试环境启动器")
    identity = ClassroomIdentity(database)
    app = create_app(identity=identity, case_mail_delivery=lambda _: None)
    original = app.router.lifespan_context

    @asynccontextmanager
    async def initialize(application):
        async with original(application):
            ready = data / ".seeded"
            if not ready.exists():
                await seed(application, database)
                ready.touch()
            # Only the provisioned reviewer may enter the separate staff portal.
            with closing(sqlite3.connect(database)) as db:
                (uid,) = db.execute(
                    "SELECT uid FROM identity WHERE email='test.stuz@student.must.edu.mo' AND name='stuZ'"
                ).fetchone()
            identity.staff_ids.add(uid)
            yield

    app.router.lifespan_context = initialize
    return app
