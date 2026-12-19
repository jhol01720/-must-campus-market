"""Rental requests use the public gateway and a real C campus server."""
import pytest
from test_campus_architecture import Campus, success


@pytest.mark.asyncio
async def test_authenticated_rental_feed(tmp_path):
    async with Campus(tmp_path).run() as env:
        user = await env.sign_in("borrower")
        assert success(await user.get("/api/rentals/items")) == {"items": []}


@pytest.mark.asyncio
async def test_rental_version_retry_privacy_and_cancel(tmp_path):
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    from test_campus_architecture import ROOT, post

    env = Campus(tmp_path)
    async with env.run():
        owner, borrower, other = [await env.sign_in(name) for name in ("owner", "borrower", "other")]

        async def write(client, action, key=None, **fields):
            return await post(client, "/rentals/actions", {"action": action, **fields}, key)

        photo = (ROOT / "tests/enhanced/fixtures/book.jpg").read_bytes()
        ref = success(await owner.post("/api/media", files={"file": ("book.jpg", photo, "image/jpeg")}))["ref"]
        listing = success(await write(owner, "publish", "loan-key", title="录音笔", description="实拍",
                                      area="macau_campus", photo=ref, rate_kind="negotiable", deposit_kind="negotiable"))
        assert (await borrower.get("/api/images/" + ref)).is_success
        assert not (await owner.delete("/api/images/" + ref)).is_success
        begin = datetime.now(ZoneInfo("Asia/Macau")) + timedelta(days=10)
        when = {"start":begin.isoformat(timespec="minutes")[:16],
                "end":(begin+timedelta(days=14)).isoformat(timespec="minutes")[:16]}
        order = success(await write(borrower, "request", "request-key", item=listing["id"], **when))
        assert order == success(await write(borrower, "request", "request-key", item=listing["id"], **when))
        ident = order["id"]
        assert (await write(owner, "confirm", id=ident, version=1)).status_code == 409
        assert (await write(other, "revise", id=ident, version=1, rent=4000, deposit=10000, **when)).status_code == 403
        assert success(await other.get("/api/rentals/orders")) == {"orders":[]}
        success(await write(owner, "revise", id=ident, version=1, rent=4000, deposit=10000, **when))
        success(await write(owner, "confirm", id=ident, version=2))
        success(await write(borrower, "note", id=ident, body="周五交接地点私聊"))
        notes = f"/api/rentals/orders/{ident}/notes"
        assert success(await other.get(notes)) == {"notes":[]}
        assert success(await owner.get(notes))["notes"][0]["body"] == "周五交接地点私聊"
        order = success(await write(borrower, "revise", id=ident, version=2, rent=4000, deposit=8000, **when))
        assert not order["owner_ok"] and not order["borrower_ok"]
        assert (await write(borrower, "confirm", id=ident, version=2)).status_code == 409
        success(await write(owner, "confirm", id=ident, version=3))
        order = success(await write(borrower, "confirm", id=ident, version=3))
        assert (order["state"],order["rent"],order["deposit"]) == ("reserved",4000,8000)
        availability = success(await other.get("/api/rentals/items",params=when))["items"][0]
        assert availability["availability"] == "booked"
        order = success(await write(owner, "cancel", id=ident))
        assert order["state"] == "cancelled"
        assert success(await other.get("/api/rentals/items",params=when))["items"][0]["availability"] == "negotiable"
    env.offset += 601
    async with env.run():
        borrower = await env.sign_in("borrower","login")
        assert success(await borrower.get("/api/rentals/orders"))["orders"][0]["state"] == "cancelled"
        assert success(await borrower.get(notes))["notes"][0]["body"] == "周五交接地点私聊"


@pytest.mark.asyncio
async def test_rental_handoff_restarts_and_releases_early_tail(tmp_path, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from test_campus_architecture import ROOT, post

    timezone = ZoneInfo("Asia/Macau")
    clock = tmp_path / "rental-clock"
    def set_now(local):
        clock.write_text(str(int(datetime.fromisoformat(local).replace(tzinfo=timezone).timestamp())))

    set_now("2031-01-30T10:00")
    monkeypatch.setenv("MCM_RENTAL_CLOCK_FILE", str(clock))
    env = Campus(tmp_path)

    async def write(client, action, **fields):
        return success(await post(client, "/rentals/actions", {"action":action, **fields}))

    async def reserve(owner, borrower, item, start, end):
        order = await write(borrower,"request",item=item,start=start,end=end)
        await write(owner,"confirm",id=order["id"],version=1)
        return await write(borrower,"confirm",id=order["id"],version=1)

    async with env.run():
        owner, borrower = [await env.sign_in(name) for name in ("owner", "borrower")]
        photo = (ROOT / "tests/enhanced/fixtures/book.jpg").read_bytes()
        ref = success(await owner.post("/api/media",files={"file":("book.jpg",photo,"image/jpeg")}))["ref"]
        listing = await write(owner,"publish",title="免费借用相机",description="带包",area="macau_offcampus",
                              photo=ref,rate_kind="free",deposit_kind="fixed",deposit=12500)
        order = await reserve(owner,borrower,listing["id"],"2031-01-31T08:00","2031-02-01T10:00")
        ident = order["id"]
        assert (order["state"],order["rent"],order["deposit"]) == ("reserved",0,12500)
        set_now("2031-01-31T08:00")
        assert (await write(owner,"pickup",id=ident))["given"] == 1
        assert (await post(owner,"/rentals/actions",{"action":"cancel","id":ident})).status_code == 409

    env.offset += 601
    async with env.run():
        owner, borrower = [await env.sign_in(name,"login") for name in ("owner", "borrower")]
        order = success(await borrower.get("/api/rentals/orders"))["orders"][0]
        assert (order["state"],order["given"],order["taken"]) == ("reserved",1,0)
        assert (await write(borrower,"pickup",id=ident))["state"] == "borrowing"
        proposal = await write(borrower,"revise",id=ident,version=1,start="2031-01-31T08:00",
                               end="2031-02-02T10:00",rent=0,deposit=12500)
        await write(borrower,"confirm",id=ident,version=proposal["version"])
        extended = await write(owner,"confirm",id=ident,version=proposal["version"])
        assert extended["active_end"] == extended["end"] and extended["state"] == "borrowing"
        assert (await write(borrower,"return",id=ident))["state"] == "borrowing"
        assert (await write(owner,"return",id=ident))["state"] == "returned"
        new = await reserve(owner,borrower,listing["id"],"2031-01-31T09:00","2031-01-31T10:00")
        assert new["state"] == "reserved"
        assert success(await borrower.get("/api/exchanges"))["trades"] == []


@pytest.mark.asyncio
async def test_rental_late_pickup_acknowledges_only_existing_handoff(tmp_path, monkeypatch):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from test_campus_architecture import ROOT, post

    clock = tmp_path / "rental-clock"
    monkeypatch.setenv("MCM_RENTAL_CLOCK_FILE", str(clock))

    def set_now(local):
        clock.write_text(str(int(datetime.fromisoformat(local).replace(tzinfo=ZoneInfo("Asia/Macau")).timestamp())))

    set_now("2031-01-30T10:00")
    async with Campus(tmp_path).run() as env:
        owner, borrower = [await env.sign_in(name) for name in ("owner", "borrower")]

        async def action(client, name, **fields):
            return await post(client, "/rentals/actions", {"action":name, **fields})

        photo = (ROOT / "tests/enhanced/fixtures/book.jpg").read_bytes()
        ref = success(await owner.post("/api/media", files={"file":("book.jpg",photo,"image/jpeg")}))["ref"]
        listing = success(await action(owner, "publish", title="翻页笔", description="实拍", area="macau_campus",
                                       photo=ref, rate_kind="free", deposit_kind="none"))

        async def reserve(start, end):
            order = success(await action(borrower, "request", item=listing["id"], start=start, end=end))
            ident = order["id"]
            success(await action(owner, "confirm", id=ident, version=1))
            return success(await action(borrower, "confirm", id=ident, version=1))["id"]

        first = await reserve("2031-01-31T08:00","2031-01-31T10:00")
        untouched = await reserve("2031-01-31T10:00","2031-01-31T12:00")
        set_now("2031-01-31T09:00")
        recorded = success(await action(owner, "pickup", id=first))
        assert (recorded["state"],recorded["given"],recorded["taken"]) == ("reserved",1,0)
        set_now("2031-01-31T13:00")
        assert (await action(owner, "pickup", id=untouched)).status_code == 409
        acknowledged = success(await action(borrower, "pickup", id=first))
        assert (acknowledged["state"],acknowledged["overdue"]) == ("borrowing",1)
        success(await action(borrower, "return", id=first))
        assert success(await action(owner, "return", id=first))["state"] == "returned"
        assert (await action(borrower, "pickup", id=untouched)).status_code == 409
