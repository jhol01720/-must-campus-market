"""Bounded MCM1 bridge; one in-flight exchange and one reader per connection."""

import asyncio
import struct
import re
from pathlib import Path

HEADER = struct.Struct("!IBBHII")
ITEM = struct.Struct("!IIIB3x64s256s")
OFFER = struct.Struct("!IIIIIB3x")
TRADE = struct.Struct("!IIIIIIBBBx")


class MarketError(Exception):
    def __init__(self, code: int, message: str, uncertain=False):
        self.code, self.message, self.uncertain = code, message, uncertain
        super().__init__(message)


MESSAGES = {
    1002: "请重新登录",
    1003: "这个账号已在线，请先退出旧窗口或命令行",
    1004: "账号或密码不正确",
    2001: "记录不存在",
    2002: "当前状态不允许此操作",
    2003: "商品已被预留、售出或下架",
    2004: "你没有操作这条记录的权限",
    2005: "你已经有一条待处理报价",
    2007: "对方与你之间已屏蔽普通联系",
    2008: "向该同学连续发送较多，请按对话中的剩余时间稍后再发",
    2009: "消息含直接辱骂，请改写后发送",
    2006: "已达到容量上限",
    9999: "保存失败，本次操作未生效，请稍后重试",
}


def _has_control(value: str) -> bool:
    return any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value)


def field(value: str, width: int, empty=True) -> bytes:
    raw = value.encode("utf-8")
    if (
        (not empty and not value.strip())
        or len(raw) >= width
        or _has_control(value)
    ):
        raise ValueError(f"内容须为单行，最多 {width - 1} 字节")
    return raw.ljust(width, b"\0")


def handoff_text(value: str) -> bytes:
    if _has_control(value) or "\u2028" in value or "\u2029" in value:
        raise ValueError("请使用单行文本")
    return field(value.strip(), 256, False)


def text(raw):
    head, sep, tail = raw.partition(b"\0")
    if not sep or any(tail):
        raise ValueError("invalid text padding")
    return head.decode("utf-8")


def item(raw):
    ident, owner, price, state, title, desc = ITEM.unpack(raw[:336])
    high = int.from_bytes(raw[13:16], "big")
    result = dict(
        item_id=ident,
        seller_id=owner,
        price_cents=price or None,
        pricing_mode="expected" if high else "fixed" if price else "unpriced",
        price_max_cents=high if high and high != price else None,
        state=state,
        title=text(title),
        description=text(desc),
        images=[],
    )
    if len(raw) == 436:
        count = raw[336]
        if count > 3:
            raise ValueError("invalid image count")
        result["images"] = [
            text(raw[337 + i * 33 : 370 + i * 33]) for i in range(count)
        ]
    return result


def offer(raw):
    return dict(
        zip(
            ("offer_id", "item_id", "buyer_id", "price_cents", "trade_id", "state"),
            OFFER.unpack(raw),
        )
    )


def trade(raw):
    return dict(
        zip(
            (
                "trade_id",
                "item_id",
                "offer_id",
                "seller_id",
                "buyer_id",
                "price_cents",
                "state",
                "seller_confirmed",
                "buyer_confirmed",
            ),
            TRADE.unpack(raw),
        )
    )


def wish(raw):
    ident, owner, price, start, enabled, keywords = struct.unpack("!IIIIB3x64s", raw)
    return dict(
        rule_id=ident,
        user_id=owner,
        max_price=price,
        start_item_id=start,
        enabled=bool(enabled),
        keywords=text(keywords),
    )


def notice(raw):
    ident, owner, iid, closed, count, *rules = struct.unpack("!IIIBB2x16I", raw)
    if count > 16:
        raise ValueError("invalid rule count")
    return dict(
        notification_id=ident,
        user_id=owner,
        item_id=iid,
        closed=bool(closed),
        rules=rules[:count],
    )


# Read-only wire commands can be repeated after reconnecting.
READ_COMMANDS = frozenset(
    int(code, 16) for code in re.findall(
        r"^MCM_QUERY\(\w+, (0x[\dA-Fa-f]+)\)$",
        (Path(__file__).resolve().parents[1] / "include/mcm_queries.def").read_text(),
        re.MULTILINE,
    )
)


class Peer:
    def __init__(self, reader, writer, timeout=5):
        self.reader, self.writer, self.timeout = reader, writer, timeout
        self.lock = asyncio.Lock()
        self.request_id = 0
        self.closed = False
        self.pending = 0
        self.user_id = 0

    @classmethod
    async def connect(cls, host, port, username, password, *, register=False):
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 5)
        self = cls(reader, writer)
        try:
            credentials = field(username, 16, False) + field(password, 32, False)
            if register:
                try:
                    await self.call(0x60, credentials)
                except MarketError as error:
                    if error.code == 2005:
                        raise MarketError(2005, "这个账号名已被使用") from error
                    raise
            raw = await self.call(1, credentials)
            _, self.user_id = struct.unpack("!II", raw)
        except BaseException:
            await self.close()
            raise
        return self

    async def close(self):
        self.closed = True
        self.writer.close()
        try:
            await asyncio.wait_for(self.writer.wait_closed(), 1)
        except (OSError, TimeoutError):
            pass

    async def call(self, kind, payload=b""):
        if self.closed:
            raise MarketError(1002, "连接已断开，请重新登录并查询最新状态")
        if self.pending >= 32:
            raise MarketError(429, "操作较多，请稍后再试")
        if len(payload) > 4096:
            raise ValueError("payload too large")
        self.pending += 1
        acquired = False
        sent = False
        try:
            await asyncio.wait_for(self.lock.acquire(), 10)
            acquired = True
            if self.closed:
                raise MarketError(1002, "连接已断开，请重新登录")
            async with asyncio.timeout(self.timeout):
                self.request_id += 1
                self.writer.write(
                    HEADER.pack(0x4D434D31, 1, kind, 0, self.request_id, len(payload))
                    + payload
                )
                sent = True
                await self.writer.drain()
                magic, version, rkind, flags, rid, length = HEADER.unpack(
                    await self.reader.readexactly(16)
                )
                if (
                    magic != 0x4D434D31
                    or version != 1
                    or rid != self.request_id
                    or length > 4096
                    or flags not in (1, 3)
                ):
                    raise ValueError("invalid frame")
                body = await self.reader.readexactly(length)
                if flags == 3:
                    if (
                        rkind != 127
                        or len(body) < 4
                        or body[2] != kind
                        or body[3] != len(body) - 4
                    ):
                        raise ValueError("invalid error")
                    code = struct.unpack("!H", body[:2])[0]
                    message = MESSAGES.get(code, "请求未被服务端接受")
                    if kind == 0x78 and re.fullmatch(rb"item [1-8]: [a-z]+", body[4:]):
                        message = body[4:].decode("ascii")
                    raise MarketError(code, message)
                if rkind != kind:
                    raise ValueError("wrong response type")
                return body
        except MarketError:
            raise
        except (
            TimeoutError,
            OSError,
            asyncio.IncompleteReadError,
            ValueError,
            asyncio.CancelledError,
        ) as error:
            if acquired:
                await self.close()
            if isinstance(error, asyncio.CancelledError):
                raise
            uncertain = sent and kind not in READ_COMMANDS
            raise MarketError(
                503,
                "连接中断，请重新登录并查询操作结果" if uncertain else "连接中断，请重新登录后刷新",
                uncertain=uncertain,
            ) from None
        finally:
            if acquired:
                self.lock.release()
            self.pending -= 1

    async def records(self, kind, scope=0, include_closed=False, *, all_prices=False):
        types = {
            "items": (0x33, 436, item),
            "offers": (0x5B, 24, offer),
            "trades": (0x5C, 28, trade),
            "wishes": (0x41, 84, wish),
            "notices": (0x43, 80, notice),
        }
        msg, size, decode = types[kind]
        after = 0
        result = []
        for _ in range(3000):
            if kind == "items":
                query = struct.pack("!IHBB", after, 8, 0, 0)
                if all_prices:
                    query += b"\x01"
            elif kind in ("offers", "trades"):
                query = struct.pack("!IBBHI", 0, scope, 0, 10, after)
            else:
                query = struct.pack(
                    "!IHBB",
                    after,
                    10,
                    int(include_closed) if kind == "notices" else 0,
                    0,
                )
            raw = await self.call(msg, query)
            if len(raw) < 8:
                raise MarketError(503, "服务返回了不完整列表")
            cursor, count, reserved = struct.unpack("!IHH", raw[:8])
            if reserved or count > 10 or len(raw) != 8 + size * count:
                raise MarketError(503, "服务返回了无效列表")
            result.extend(
                decode(raw[8 + i * size : 8 + (i + 1) * size]) for i in range(count)
            )
            if not cursor:
                return result
            if cursor <= after:
                raise MarketError(503, "列表游标异常")
            after = cursor
        raise MarketError(503, "列表超过容量上限")
