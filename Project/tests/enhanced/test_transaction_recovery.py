"""Step seven: commit/ack boundary, durable result and private UDP refresh."""

import asyncio
from contextlib import closing, asynccontextmanager
import json
import socket
import struct
import sqlite3
from uuid import uuid4

import pytest

from gateway.protocol import HEADER, MarketError
from move_out_evidence import active_reservations
from test_campus_architecture import Campus, catalog, listing, post, success
from test_meetings import FIRST, SECOND, confirm, expected, reserve, set_fields
from test_move_out import START, batch, epoch, negotiate

pytestmark = pytest.mark.asyncio


def record(case, **values):
    print(
        "RECOVERY_RESULT",
        json.dumps({"case": case, **values}, ensure_ascii=False, sort_keys=True),
    )


def drop_success(monkeypatch, env, name, opcode, committed):
    """Read the real success frame at the gateway boundary but never deliver its body to Peer.call."""
    peer = next(s.peer for s in env.app.state.sessions.values() if s.username == name)
    read = peer.reader.readexactly
    next_header = True
    discard = False

    async def filter_body(size):
        nonlocal next_header, discard
        data = await read(size)
        if next_header:
            _, _, kind, flags, _, _ = HEADER.unpack(data)
            discard = (kind, flags) == (opcode, 1)
            next_header = False
        else:
            next_header = True
            if discard:
                committed()
                raise asyncio.IncompleteReadError(b"", size)
        return data

    monkeypatch.setattr(peer.reader, "readexactly", filter_body)


async def test_publish_commit_loss_and_rollback(tmp_path, monkeypatch):
    env = Campus(tmp_path)
    key = str(uuid4())
    async with env.run():
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        success(await post(buyer, "/wishes", {"keywords": "教材", "max_price": 5000}))
        payload = listing()
        with closing(sqlite3.connect(env.database)) as db:
            db.execute(
                "CREATE TRIGGER reject_receipt BEFORE INSERT ON receipt BEGIN SELECT RAISE(ABORT,'injected rollback'); END"
            )
            failed = await post(seller, "/items", payload, key)
            assert failed.is_error and failed.json()["uncertain"] is False
            assert (await seller.get("/api/publications/" + key)).status_code == 404
            assert (
                not await catalog(buyer)
                and not success(await buyer.get("/api/inbox"))["notices"]
            )
            db.execute("DROP TRIGGER reject_receipt")

            def committed():
                assert db.execute("SELECT count(*) FROM receipt").fetchone() == (1,)
                assert db.execute("SELECT count(*) FROM catalog").fetchone() == (1,)

            drop_success(monkeypatch, env, "seller", 0x61, committed)
            lost = await post(seller, "/items", payload, key)
            assert lost.status_code == 503 and lost.json()["uncertain"] is True
    env.offset += 61
    async with env.run():
        seller, buyer = [await env.sign_in(n, "login") for n in ("seller", "buyer")]
        path = "/api/publications/" + key
        assert (await buyer.get(path)).status_code == 404
        receipt = success(await seller.get(path))
        assert all(receipt[k] == v for k, v in payload.items())
        conflict = await post(seller, "/items", {**payload, "city": "zhuhai"}, key)
        assert conflict.status_code == 409
        success(await post(seller, "/logout"))
        env.offset += 61
        seller = await env.sign_in("seller", "login")
        assert success(await post(seller, "/items", payload, key)) == receipt
        assert [r["item_id"] for r in await catalog(buyer)] == [receipt["item_id"]]
        notices = success(await buyer.get("/api/inbox"))["notices"]
        assert [r["item_id"] for r in notices] == [receipt["item_id"]]
        record(
            "A05",
            operation=key,
            payload=payload,
            rollback=failed.json(),
            interrupted=lost.json(),
            post_restart_receipt=receipt,
            retry_item=receipt["item_id"],
            notices=notices,
            other_account=404,
            changed_payload=409,
        )


async def test_lamp_race_with_success_dropped(tmp_path, monkeypatch):
    env = Campus(tmp_path)
    clock = tmp_path / "move-clock"
    clock.write_text(str(epoch(START) - 3600))
    monkeypatch.setenv("MCM_MOVE_CLOCK_FILE", str(clock))
    names = ("buyera", "buyerb")
    keys = [str(uuid4()), str(uuid4())]
    async with env.run():
        seller, *buyers = [await env.sign_in(n) for n in ("seller", *names)]
        receipt = success(await post(seller, "/move-batches", batch(count=2)))
        lamp, chair = receipt["item_ids"]
        ready = [await negotiate(seller, b, lamp, receipt["batch_id"]) for b in buyers]
        peer = next(
            s.peer for s in env.app.state.sessions.values() if s.username == names[0]
        )
        invalid_flag = uuid4().bytes + struct.pack(
            "!IIIB", ready[0][0], receipt["batch_id"], ready[0][1]["version"], 2
        )
        with pytest.raises(MarketError) as err:
            await peer.call(0x7C, invalid_flag)
        assert err.value.code == 1001
        with closing(sqlite3.connect(env.database)) as db:

            def committed():
                assert len(active_reservations(env.database, lamp)) == 1
                assert db.execute(
                    "SELECT count(*) FROM exchange_notice WHERE kind=3"
                ).fetchone() == (2,)

            for n in names:
                drop_success(monkeypatch, env, n, 0x7C, committed)
            answers = await asyncio.gather(
                *(
                    post(b, f"/offers/{oid}/move-agree", payload, key)
                    for b, (oid, payload), key in zip(buyers, ready, keys)
                )
            )
            assert sorted(r.status_code for r in answers) == [409, 503]
            win = next(i for i, r in enumerate(answers) if r.status_code == 503)
            assert answers[win].json()["uncertain"]
    env.offset += 61
    async with env.run():
        owner = await env.sign_in(names[win], "login")
        loser = await env.sign_in(names[1 - win], "login")
        key = keys[win]
        oid, payload = ready[win]
        path = f"/offers/{oid}/move-agree"
        assert (await loser.get("/api/move-operations/" + key)).status_code == 404
        receipt = success(await owner.get("/api/move-operations/" + key))
        assert receipt["trade_id"] > 0
        assert (
            await post(owner, path, {**payload, "version": 99}, key)
        ).status_code == 409
        success(await post(owner, "/logout"))
        env.offset += 61
        owner = await env.sign_in(names[win], "login")
        assert success(await post(owner, path, payload, key)) == receipt
        orders = active_reservations(env.database, lamp)
        assert [r["trade_id"] for r in orders] == [receipt["trade_id"]]
        with closing(sqlite3.connect(env.database)) as db:
            notices = db.execute(
                "SELECT recipient,thread,kind FROM exchange_notice WHERE kind=3"
            ).fetchall()
        assert len(notices) == 2 and len({row[0] for row in notices}) == 2
        assert all(row[1] == oid for row in notices)
        assert success(await loser.get(f"/api/items/{chair}"))["state"] == 1
        record(
            "M02",
            item=lamp,
            chair=chair,
            winner=names[win],
            operation=key,
            payload=payload,
            interrupted=answers[win].json(),
            competitor=answers[1 - win].json(),
            post_restart_receipt=receipt,
            active_orders=orders,
            notices=notices,
            changed_payload=409,
            other_account=404,
        )


class PrivateHintRelay(asyncio.DatagramProtocol):
    """Forward a single watcher, with a switchable one-packet loss between sockets."""

    def __init__(self, upstream_port):
        self.gateway = ("127.0.0.1", upstream_port)
        self.receiver = None
        self.drop_next = False
        self.dropped = asyncio.Queue()

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, packet, source):
        if source == self.gateway:
            if self.drop_next and packet.startswith(b"M7H"):
                self.drop_next = False
                self.dropped.put_nowait(packet)
                return
            self.transport.sendto(packet, self.receiver)
        elif self.receiver is None or self.receiver == source:
            self.receiver = source
            self.transport.sendto(packet, self.gateway)


@asynccontextmanager
async def udp_relay(port):
    loop = asyncio.get_running_loop()
    transport, relay = await loop.create_datagram_endpoint(
        lambda: PrivateHintRelay(port), local_addr=("127.0.0.1", 0)
    )
    try:
        yield relay, transport.get_extra_info("sockname")[1]
    finally:
        transport.close()


async def test_private_meeting_udp_loss_and_stale_datagrams(tmp_path):
    async with Campus(tmp_path).run() as env:
        seller, buyer, outside = [
            await env.sign_in(n) for n in ("seller", "buyer", "guest")
        ]
        _, _, trade = await reserve(seller, buyer)
        path = trade + "/meeting"
        subscribe = path + "/udp"
        assert (await post(outside, subscribe)).status_code == 404
        info = success(await post(buyer, subscribe))
        from gateway.meeting_watch import MeetingWatch

        async with (
            udp_relay(info["port"]) as (relay, relay_port),
            MeetingWatch(
                buyer, trade, "127.0.0.1", {**info, "port": relay_port}
            ) as watch,
        ):
            first = success(await post(seller, path, set_fields(0, FIRST)))
            old_hint = await watch.receive(timeout=4)
            assert await watch.refresh() == first
            success(await post(buyer, path, confirm(1)))
            success(await post(seller, path, confirm(1)))
            old_confirmed = await watch.refresh()
            assert old_confirmed == expected(1, FIRST, True, True)
            relay.drop_next = True
            changed = success(await post(seller, path, set_fields(1, SECOND)))
            missed = await asyncio.wait_for(relay.dropped.get(), 4)
            with pytest.raises(TimeoutError):
                await watch.receive(timeout=0.35)
            assert watch.current == old_confirmed
            assert old_hint != missed
            stale = await post(buyer, path, confirm(1))
            assert stale.status_code == 409
            assert (
                await watch.refresh()
                == changed
                == success(await seller.get("/api" + path))
            )
            assert changed == expected(2, SECOND)
            updated = success(await post(buyer, path, confirm(2)))
            assert await watch.handle(b"invalid packet") == changed
            # Reinject the exact old bytes, twice, through the original UDP source.
            for _ in range(2):
                relay.transport.sendto(old_hint, relay.receiver)
                assert await watch.handle(await watch.receive(timeout=4)) == updated
            assert watch.current == success(await seller.get("/api" + path))
            record(
                "BB-04/BB-07",
                trade=trade,
                old=old_confirmed,
                missed_bytes=len(missed),
                receiver_wait="timeout after relay discarded V2",
                missed_event=missed[-8:].hex(),
                stale_event=old_hint[-8:].hex(),
                packet_format="M7H + opaque receiver challenge (no business fields)",
                stale_confirm=stale.json(),
                manual_refresh=changed,
                final=watch.current,
                duplicated_old_frames=2,
                outsider=404,
            )


async def test_damaged_private_receipt_is_not_reported_missing(tmp_path):
    async with Campus(tmp_path).run() as env:
        seller = await env.sign_in("seller")
        key = str(uuid4())
        success(await post(seller, "/items", listing(), key))
        with closing(sqlite3.connect(env.database)) as db, db:
            db.execute("UPDATE receipt SET result=x'01'")
        broken = await seller.get("/api/publications/" + key)
        assert broken.is_error and broken.json()["code"] == 9999


async def test_unverified_receiver_and_signed_out_receiver_remain_silent(tmp_path):
    from gateway.meeting_watch import MeetingWatch

    async with Campus(tmp_path).run() as env:
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        _, _, trade = await reserve(seller, buyer)
        path = trade + "/meeting"
        info = success(await post(buyer, path + "/udp"))
        loop = asyncio.get_running_loop()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as wrong:
            wrong.setblocking(False)
            await loop.sock_connect(wrong, ("127.0.0.1", info["port"]))
            token = bytes.fromhex(info["token"])
            await loop.sock_sendall(wrong, b"M7S" + token)
            challenge = await asyncio.wait_for(loop.sock_recv(wrong, 64), 2)
            assert len(challenge) == 27 and challenge.startswith(b"M7C")
            await loop.sock_sendall(wrong, b"M7A" + token + bytes(24))
            success(await post(seller, path, set_fields(0, FIRST)))
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(loop.sock_recv(wrong, 64), 0.75)
        replacement = success(await post(buyer, path + "/udp"))
        async with MeetingWatch(buyer, trade, "127.0.0.1", replacement) as watch:
            success(await post(buyer, "/logout"))
            success(await post(seller, path, set_fields(1, SECOND)))
            with pytest.raises(TimeoutError):
                await watch.receive(timeout=0.75)


async def test_overlapping_refresh_cannot_restore_older_meeting():
    """Hold the earlier HTTP snapshot while another refresh is scheduled."""
    import httpx
    from gateway.meeting_watch import MeetingWatch

    first_read = asyncio.Event()
    release = asyncio.Event()
    requests = 0

    async def delayed(request):
        nonlocal requests
        requests += 1
        snapshot = requests
        if snapshot == 1:
            first_read.set()
            await release.wait()
        return httpx.Response(200, json={"version": snapshot})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(delayed), base_url="http://testserver"
    ) as client:
        watch = MeetingWatch(
            client, "/trades/1", "127.0.0.1", {"port": 1, "token": "00" * 24}
        )
        first = asyncio.create_task(watch.refresh())
        await asyncio.wait_for(first_read.wait(), 1)
        second = asyncio.create_task(watch.refresh())
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(first, second)
        assert watch.current == {"version": 2}


@pytest.mark.parametrize("channel", ["healthy", "unavailable", "handshake-timeout"])
async def test_normal_cli_otp_and_real_udp_screen(tmp_path, monkeypatch, channel):
    """Run the student command as a child process with real HTTP, MCM1 and private UDP."""
    import signal
    import sys
    import uvicorn
    from test_campus_architecture import ROOT

    async with Campus(tmp_path).run() as env:
        seller, buyer = [await env.sign_in(n) for n in ("seller", "buyer")]
        _, _, trade = await reserve(seller, buyer)
        if channel == "unavailable":
            monkeypatch.setenv("MCM_MEETING_UDP_PORT", "65536")
        if channel == "handshake-timeout":
            monkeypatch.setattr(
                env.app.state.meeting_hints,
                "datagram_received",
                lambda data, addr: None,
            )
        success(await post(buyer, "/logout"))
        env.offset += 61
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen(8)
            port = listener.getsockname()[1]
            server = uvicorn.Server(
                uvicorn.Config(
                    env.app, lifespan="off", log_level="error", access_log=False
                )
            )
            serving = asyncio.create_task(server.serve(sockets=[listener]))
            proc = None
            try:
                async with asyncio.timeout(18):
                    while not server.started:
                        await asyncio.sleep(0.01)
                    proc = await asyncio.create_subprocess_exec(
                        sys.executable,
                        str(ROOT / "scripts/watch_meeting.py"),
                        "--gateway",
                        f"http://127.0.0.1:{port}",
                        "--trade",
                        trade.split("/")[-1],
                        stdin=asyncio.subprocess.PIPE,
                        stdout=asyncio.subprocess.PIPE,
                        stderr=asyncio.subprocess.PIPE,
                        start_new_session=True,
                    )
                    email = "test.buyer@student.must.edu.mo"
                    proc.stdin.write((email + "\n").encode())
                    while (email, "login") not in env.mail:
                        await asyncio.sleep(0.01)
                    proc.stdin.write((env.mail.pop((email, "login")) + "\n").encode())
                    await proc.stdin.drain()
                    initial = (await proc.stdout.readline()).decode()
                    assert "当前约定" in initial and '"version": 0' in initial
                    success(
                        await post(seller, trade + "/meeting", set_fields(0, FIRST))
                    )
                    observed = (await proc.stdout.readline()).decode().strip()
                    action = "定向提示后查询" if channel == "healthy" else "定时刷新"
                    while observed and action not in observed:
                        observed = (await proc.stdout.readline()).decode().strip()
                    assert (
                        action in observed
                        and FIRST["place"] in observed
                        and '"version": 1' in observed
                    )
                    record(
                        "BB-07-CLI",
                        entry="watch_meeting.py",
                        channel=channel,
                        output=observed,
                    )
            finally:
                if proc is not None and proc.returncode is None:
                    proc.send_signal(signal.SIGINT)
                    try:
                        await asyncio.wait_for(proc.communicate(), 3)
                    except TimeoutError:
                        proc.kill()
                        await proc.communicate()
                server.should_exit = True
                await serving


@pytest.mark.parametrize("mode,upper", [("fixed", None), ("expected", 4500)])
async def test_receipt_for_listing_with_media_declaration(tmp_path, mode, upper):
    from test_campus_architecture import ROOT

    env = Campus(tmp_path)
    key = str(uuid4())
    async with env.run():
        seller = await env.sign_in("seller")
        photo = (ROOT / "tests/enhanced/fixtures/book.jpg").read_bytes()
        ref = success(
            await seller.post(
                "/api/images", files={"file": ("book.jpg", photo, "image/jpeg")}
            )
        )["ref"]
        body = dict(
            listing(),
            images=[ref],
            pricing_mode=mode,
            price_max_cents=upper,
            declarations={ref: "illustration"},
        )
        committed = success(await post(seller, "/items", body, key))
    env.offset += 61
    async with env.run():
        seller = await env.sign_in("seller", "login")
        actual = success(await seller.get("/api/publications/" + key))
        assert actual == committed
        assert success(await post(seller, "/items", body, key)) == committed
        success(await post(seller, "/logout"))
        env.offset += 61
        seller = await env.sign_in("seller", "login")
        changed = await post(
            seller, "/items", {**body, "declarations": {ref: "ai"}}, key
        )
        assert changed.status_code == 409 and changed.json()["code"] == 2005


async def test_fallback_obeys_authorization_and_logout(tmp_path, monkeypatch):
    import httpx
    from scripts.watch_meeting import observe

    monkeypatch.setenv("MCM_MEETING_UDP_PORT", "65536")
    async with Campus(tmp_path).run() as env:
        seller, buyer, visitor = [
            await env.sign_in(n) for n in ("seller", "buyer", "guest")
        ]
        _, _, trade = await reserve(seller, buyer)
        with pytest.raises(httpx.HTTPStatusError) as denied:
            await observe(visitor, trade, "127.0.0.1")
        assert denied.value.response.status_code == 404
        first_read = asyncio.Event()

        async def received(response):
            if response.url.path.endswith("/meeting") and response.is_success:
                first_read.set()

        buyer.event_hooks["response"].append(received)
        observing = asyncio.create_task(observe(buyer, trade, "127.0.0.1"))
        try:
            await asyncio.wait_for(first_read.wait(), 3)
            success(await post(buyer, "/logout"))
            with pytest.raises(httpx.HTTPStatusError) as signed_out:
                await asyncio.wait_for(observing, 7)
            assert signed_out.value.response.status_code == 401
        finally:
            observing.cancel()
            await asyncio.gather(observing, return_exceptions=True)
