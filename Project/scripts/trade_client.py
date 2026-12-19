"""Replay both participants through the HTTP gateway on machine B (or via an SSH tunnel)."""

import argparse
import asyncio
from contextlib import AsyncExitStack
from datetime import datetime, timezone
import getpass
import json
from pathlib import Path
import platform
import sys
import uuid

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def replay(args, events, clients):
    def record(**fields):
        events.write(
            json.dumps(
                {"utc": datetime.now(timezone.utc).isoformat(), **fields},
                ensure_ascii=False,
            )
            + "\n"
        )
        events.flush()

    async def request(name, method, path, *, status=200, **kwargs):
        response = await clients[name].request(
            method,
            "/api" + path,
            headers={"X-Operation-Id": str(uuid.uuid4())},
            **kwargs,
        )
        trace = response.headers.get("X-Market-Trace")
        record(
            role=name,
            method=method,
            path=path,
            status=response.status_code,
            trace=trace,
        )
        assert trace, "未连到双机测试网关"
        assert response.status_code == status, (
            path,
            response.status_code,
            response.text[:160],
        )
        return response.json()

    async def auth(name, purpose):
        address = f"test.{name}@student.must.edu.mo"
        challenge = await request(
            name,
            "POST",
            "/auth/challenges",
            json={"email": address, "username": name, "purpose": purpose},
        )
        assert "test_code" not in challenge, "The code belongs in the host inbox."
        if args.local_mailbox:
            code = (args.local_mailbox / (name + ".code")).read_text().strip()
        else:
            code = getpass.getpass(
                f"请从 A 端临时收件箱读取 {name}.code 并输入验证码："
            ).strip()
        user = await request(
            name,
            "POST",
            "/auth/verify",
            json={**challenge, "code": code, "purpose": purpose, **({"password":"Classroom-2026"} if purpose=="register" else {})},
        )
        assert (await request(name, "GET", "/me"))["user_id"] == user["user_id"]
        record(role=name, purpose=purpose, uid=user["user_id"])

    seller, buyer = clients
    record(
        platform=platform.platform(), endpoint=args.url, route="HTTP→gateway→MCM1/TCP"
    )
    for name in clients:
        await auth(name, "register")
        await request(name, "POST", "/logout", json={})
    print("等候 61 秒后，使用测试收件箱重新登录。", flush=True)
    await asyncio.sleep(61)
    for name in clients:
        await auth(name, "login")
    with (ROOT / "tests/enhanced/fixtures/book.jpg").open("rb") as book:
        ref = (
            await request(
                seller,
                "POST",
                "/images",
                files={"file": ("book.jpg", book, "image/jpeg")},
            )
        )["ref"]
    item = (
        await request(
            seller,
            "POST",
            "/items",
            json={
                "city": "zhuhai",
                "title": "双机验收教材",
                "price_cents": 4000,
                "description": "封面折痕",
                "images": [ref],
            },
        )
    )["item_id"]
    assert item in [
        row["item_id"] for row in (await request(buyer, "GET", "/catalog"))["items"]
    ]
    offer = (await request(buyer, "POST", f"/items/{item}/inquiry", json={}))[
        "offer_id"
    ]
    thread = f"/offers/{offer}"
    message = "澳门交收，可以按 40 成交"
    await request(buyer, "POST", thread + "/messages", json={"text": message})
    assert (await request(seller, "GET", thread + "/conversation"))["messages"][-1][
        "text"
    ] == message
    await request(buyer, "POST", thread + "/agree-listed", json={"version": 0})
    result = await request(seller, "POST", thread + "/agree", json={"version": 1})
    tid = result["trade_id"]
    path = f"/trades/{tid}/meeting"
    first = {
        "action": "set",
        "area": "macau_campus",
        "time": "2028-03-01T10:00",
        "place": "图书馆前台",
    }
    second = {
        "action": "set",
        "area": "macau_offcampus",
        "time": "2028-03-02T11:00",
        "place": "商场服务台",
    }
    from gateway.meeting_watch import MeetingWatch

    info = await request(buyer, "POST", path + "/udp", json={})
    async with MeetingWatch(
        clients[buyer], f"/trades/{tid}", args.udp_host, info
    ) as watch:
        await request(seller, "POST", path, json={"version": 0, **first})
        old = await watch.receive(timeout=5)
        assert (await watch.handle(old))["version"] == 1
        for name in [seller, buyer]:
            await request(name, "POST", path, json={"action": "confirm", "version": 1})
        await request(seller, "POST", path, json={"version": 1, **second})
        lost = await watch.receive(timeout=5)
        record(role=buyer, phase="discard_before_dispatch", bytes=len(lost), trade=tid)
        await request(
            buyer, "POST", path, status=409, json={"action": "confirm", "version": 1}
        )
        authoritative = await watch.refresh()
        assert authoritative == await request(seller, "GET", path)
        assert authoritative == await watch.handle(old)
        assert all(authoritative[k] == second[k] for k in ("area", "time", "place"))
        assert authoritative["version"] == 2 and not any(
            authoritative[k] for k in ("buyer_confirmed", "seller_confirmed")
        )
        record(
            role=buyer,
            phase="replayed_first_hint",
            trade=tid,
            authoritative=authoritative,
        )
    for name in [buyer, seller]:
        confirmed = await request(
            name, "POST", path, json={"version": 2, "action": "confirm"}
        )
    assert confirmed["buyer_confirmed"] and confirmed["seller_confirmed"]
    assert (await request(buyer, "POST", f"/trades/{tid}/complete", json={}))[
        "state"
    ] == 3
    for name in clients:
        trades = (await request(name, "GET", "/exchanges"))["trades"]
        assert [
            (row["trade_id"], row["state"], row["price_cents"]) for row in trades
        ] == [(tid, 3, 4000)]
    record(
        item=item,
        offer=offer,
        trade=tid,
        refreshed=authoritative,
        confirmed=confirmed,
        effective_orders=1,
        agreed_price_cents=4000,
    )
    print(f"商品 #{item}，会话 #{offer}，订单 #{tid}。双方复核第 2 版并完成交易。")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--local-mailbox", type=Path, help="仅单机排练使用 A 端控制台显示的临时目录"
    )
    parser.add_argument(
        "--udp-host", default="127.0.0.1", help="A 端定向 UDP 的可达地址"
    )
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncExitStack() as stack:
        clients = {
            name: await stack.enter_async_context(
                httpx.AsyncClient(
                    base_url=args.url,
                    timeout=15,
                    trust_env=False,
                    headers={"x-mcm-client": "web"},
                )
            )
            for name in ("stuA", "stuB")
        }
        events = stack.enter_context(args.output.open("x"))
        await replay(args, events, clients)


if __name__ == "__main__":
    asyncio.run(main())
