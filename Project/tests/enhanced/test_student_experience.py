"""Real HTTP / native service regression cases for the student UI."""
import sqlite3
import pytest
from test_campus_architecture import Campus, listing, post, success, catalog, ROOT

pytestmark = pytest.mark.asyncio


async def test_rename_keeps_identity_and_monthly_budget(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        a = await env.sign_in("xiaoyu")
        await env.sign_in("xiaoli")
        uid = success(await a.get("/api/me"))["user_id"]
        assert success(await a.get("/api/profile"))["remaining"] == 3
        for name, left in (("xiaoyu",3),("fish1",2),("fish2",1),("fish3",0)):
            assert (await post(a,"/profile",{"username":"Xiaoli"})).status_code == 409
            assert success(await post(a,"/profile",{"username":name})) == {"username":name,"remaining":left}
        assert (await post(a,"/profile",{"username":"fish4"})).status_code == 409
        assert success(await a.get("/api/me")) == {"user_id":uid,"username":"fish3"}
    env.offset += 61
    async with env.run():
        a = await env.client()
        identity = success(await post(a,"/auth/verify",await env.challenge(a,"xiaoyu","login")))
        assert identity == {"user_id":uid,"username":"fish3"}
        assert success(await a.get("/api/profile"))["remaining"] == 0
        with sqlite3.connect(env.database) as db:
            db.execute("UPDATE nickname_usage SET month='2020-01'")
        assert success(await post(a,"/profile",{"username":"fish4"}))["remaining"] == 2


async def test_edit_consent_media_and_restart(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        a,b = await env.sign_in("xiaoyu"),await env.sign_in("xiaoli")
        body = dict(listing("zhuhai","宿舍阅读灯"),category="electric")
        iid = success(await post(a,"/items",body))["item_id"]
        path = f"/items/{iid}"
        for term in ("臺燈","台灯","宿舍灯","宿舍 阅读灯"):
            assert [x["item_id"] for x in await catalog(b,q=term)] == [iid]
        assert (await b.get("/api"+path+"?editing=true")).status_code == 403
        orig = success(await a.get("/api"+path+"?editing=true"))
        assert orig["version"] == 0
        thread = "/offers/"+str(success(await post(b,path+"/inquiry"))["offer_id"])
        success(await post(b,thread+"/messages",{"text":"能改价吗？"}))
        success(await post(b,thread+"/price",{"price_cents":3800,"version":0}))
        success(await post(b,thread+"/agree",{"version":1}))
        ref = success(await a.post("/api/images",files={"file":("lamp.jpg",(ROOT/"tests/enhanced/fixtures/lamp.jpg").read_bytes(),"image/jpeg")}))["ref"]
        changed = dict(body,version=0,price_cents=3800,images=[ref],title="课桌灯",category="digital",
                       city="macau_campus",declarations={ref:"illustration"})
        assert (await post(b,path+"/edit",changed)).status_code == 403
        assert success(await post(a,path+"/edit",changed))["item_id"] == iid
        assert (await post(a,path+"/edit",changed)).status_code == 409
        assert (await post(a,thread+"/agree",{"version":1})).status_code == 409
        assert not success(await post(a,thread+"/agree",{"version":2}))["trade_id"]
        assert not await catalog(b,q="宿舍灯")
    env.offset += 61
    async with env.run():
        a,b = await env.sign_in("xiaoyu","login"),await env.sign_in("xiaoli","login")
        item = success(await a.get("/api"+path+"?editing=true"))
        assert item["version"] == 1 and item["images"] == [ref]
        assert item["declarations"][ref] == "illustration"
        assert item["price_cents"] == 3800
        assert [x["item_id"] for x in await catalog(b,city="macau_campus",category="digital",q="台灯")] == [iid]
        assert success(await post(b,thread+"/agree",{"version":2}))["trade_id"]
        assert (await post(a,path+"/edit",dict(changed,version=1))).status_code == 409


async def test_more_categories_keep_legacy_codes(tmp_path):
    env = Campus(tmp_path)
    async with env.run():
        a = await env.sign_in("xiaoyu")
        success(await post(a,"/items",dict(listing(),category="book")))
        success(await post(a,"/items",dict(listing(title="陶瓷马克杯"),category="other")))
    with sqlite3.connect(env.database) as db:
        db.executescript("""
            ALTER TABLE item_category RENAME TO backup_category;
            CREATE TABLE item_category(item INTEGER PRIMARY KEY REFERENCES catalog(id),code INTEGER NOT NULL CHECK(code BETWEEN 1 AND 3));
            INSERT INTO item_category SELECT * FROM backup_category;
            DROP TABLE backup_category;
        """)
    env.offset += 61
    async with env.run():
        a = await env.sign_in("xiaoyu","login")
        assert len(await catalog(a,category="book",q="課本")) == 1
        assert len(await catalog(a,category="other",q="杯子")) == 1
        for key in ("daily","sports","hobby","clothing"):
            success(await post(a,"/items",dict(listing(),category=key)))
            assert len(await catalog(a,category=key)) == 1

