#!/usr/bin/env python3
"""用自己的学生账号读取订单，接收定向 UDP 提示，漏包时定期刷新。"""

import argparse
import asyncio
from getpass import getpass
import ipaddress
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from gateway.meeting_watch import MeetingWatch


def display(label, snapshot):
    print(label, json.dumps(snapshot, ensure_ascii=False), flush=True)


async def observe(client, trade, udp_host):
    path = "/api" + trade + "/meeting"
    subscription = await client.post(path + "/udp")
    if subscription.status_code != 503:
        subscription.raise_for_status()
        info = subscription.json()
        renew = asyncio.get_running_loop().time() + info["expires_in"] - 10
        try:
            async with MeetingWatch(client, trade, udp_host, info) as watch:
                display("当前约定", await watch.refresh())
                while asyncio.get_running_loop().time() < renew:
                    try:
                        hint = await watch.receive(timeout=5)
                    except TimeoutError:
                        display("定时刷新", await watch.refresh())
                    else:
                        display("定向提示后查询", await watch.handle(hint))
            return
        except OSError:
            # UDP registration or delivery failed. HTTP authorization still applies.
            pass
    print(
        "定向 UDP 暂不可用，每五秒刷新订单，三十秒后重新订阅。",
        file=sys.stderr,
        flush=True,
    )
    for i in range(6):
        current = await client.get(path)
        current.raise_for_status()
        display("定时刷新" if i else "当前约定", current.json())
        await asyncio.sleep(5)


async def run(args):
    url = urlsplit(args.gateway)
    if not url.hostname or url.username or url.password:
        raise ValueError("请指定网关地址")
    if url.scheme != "https":
        try:
            local = (
                url.hostname == "localhost"
                or ipaddress.ip_address(url.hostname).is_loopback
            )
        except ValueError:
            local = False
        if url.scheme != "http" or not local:
            raise ValueError("请用 HTTPS 或本机 SSH 转发连接网关")
    trade = "/trades/" + str(args.trade)
    async with httpx.AsyncClient(
        base_url=args.gateway, headers={"x-mcm-client": "web"}, trust_env=False
    ) as client:
        challenge = await client.post(
            "/api/auth/challenges",
            json={"email": input("学生邮箱：").strip(), "purpose": "login"},
        )
        challenge.raise_for_status()
        login = await client.post(
            "/api/auth/verify",
            json={
                "purpose": "login",
                "challenge_id": challenge.json()["challenge_id"],
                "code": getpass("邮箱验证码：").strip(),
            },
        )
        login.raise_for_status()
        try:
            while True:
                await observe(client, trade, args.udp_host or url.hostname)
        finally:
            await client.post("/api/logout")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gateway", default="http://127.0.0.1:8000")
    parser.add_argument("--trade", type=int, required=True)
    parser.add_argument("--udp-host", help="UDP 网关 IPv4 地址，默认与 HTTP 网关相同")
    try:
        asyncio.run(run(parser.parse_args()))
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, httpx.HTTPError) as exc:
        sys.exit(str(exc))
