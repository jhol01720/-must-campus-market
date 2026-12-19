"""Campus private wish cancellation and post-purchase decisions."""

import hashlib
import struct
from typing import Annotated, Literal

from fastapi import Path, Request
from pydantic import Field

from .wanted import read_wanted_page, expanded_description

from .models import Input
from .protocol import MarketError, field, text

ID = Annotated[int, Path(ge=1, le=0xFFFFFFFF)]
PROMPT = struct.Struct("!III64s64s")


class WishDecision(Input):
    decision: Literal["keep", "cancel"]


CITIES = (None, "macau", "zhuhai", "macau_campus", "macau_offcampus", "both")
CARD = struct.Struct("!IIIBBBx64s64s4x")


class WishCardInput(Input):
    rule_id: int = Field(default=0, ge=0, le=0xffffffff)
    post_id: int = Field(default=0, ge=0, le=0xffffffff)
    title: str
    note: str = Field(default="", max_length=500)
    city: Literal["macau", "zhuhai", "macau_campus", "macau_offcampus", "both"] | None = None
    private_budget: int = Field(default=0, ge=0, le=9999999)
    public_budget: int = Field(default=0, ge=0, le=9999999)
    public: bool = False
    done: bool = False


async def read_wish_book(s):
    raw = await s.peer.call(0x49)
    if len(raw) % CARD.size:
        raise MarketError(503, "心愿卡格式错误")
    public = {}
    before = 0
    while True:
        page = await read_wanted_page(s, mine=True, before=before)
        public.update((post["id"], post) for post in page["posts"])
        before = page["next_before"]
        if not before:
            break
    cards = []
    for rid, pid, budget, city, done, enabled, title, note in CARD.iter_unpack(raw):
        post = public.pop(pid, None)
        shared = bool(post and post["status"] != "withdrawn")
        private_note = await expanded_description(s, rid, text(note), public=False) if not shared else ""
        cards.append(dict(rule_id=rid, post_id=pid, title=post["title"] if shared else text(title),
                          city=CITIES[city] or (post.get("area") if shared else None),
                          note=(post.get("condition") or "") if shared else private_note,
                          private_budget=budget, public_budget=post.get("budget_cents", 0) if shared else 0,
                          public=shared, done=post["status"] != "open" if shared else bool(done), enabled=bool(enabled)))
    for post in public.values():
        if post["status"] != "withdrawn":
            cards.append(dict(rule_id=0, post_id=post["id"], title=post["title"], city=post.get("area"),
                              note=post.get("condition", ""), private_budget=0, public_budget=post.get("budget_cents", 0),
                              public=True, done=post["status"] != "open", enabled=False))
    return cards


def install_wish_routes(app, S, mutate):
    @app.get("/api/wish-cards")
    async def book(s: S):
        return {"cards": await read_wish_book(s)}

    @app.post("/api/wish-cards")
    async def save_card(data: WishCardInput, request: Request, s: S):
        async def run():
            nonce = hashlib.sha256(request.headers["x-operation-id"].encode()).digest()[:16]
            wire = nonce + struct.pack("!IIIIBBB", data.rule_id, data.post_id, data.private_budget,
                                       data.public_budget, CITIES.index(data.city), data.done, data.public)
            description = data.note.strip()
            encoded = description.encode("utf-8")
            single_line = " ".join(description.splitlines()).replace("\t", " ")
            extended = single_line != description or len(encoded) > 63
            preview = single_line.encode("utf-8")[:60].decode("utf-8", errors="ignore") + "…" if extended else description
            wire += field(data.title.strip(), 64, False) + field(preview, 64)
            if extended:
                wire += encoded
            reply = await s.peer.call(0x4a, wire)
            if len(reply) != 4:
                raise MarketError(503, "保存心愿的回执格式错误", uncertain=True)
            return {"rule_id": struct.unpack("!I", reply)[0]}

        return await mutate(request, s, run)

    @app.post("/api/wishes/{rid}/cancel")
    async def cancel_wish(rid: ID, data: Input, request: Request, s: S):
        async def run():
            wire = struct.pack("!I", rid)
            if await s.peer.call(0x45, wire) != wire:
                raise MarketError(503, "取消心愿的回执格式错误", uncertain=True)
            return {"rule_id": rid}

        return await mutate(request, s, run)

    @app.get("/api/wish-prompts")
    async def pending_wishes(s: S):
        raw = await s.peer.call(0x46, b"")
        if len(raw) % PROMPT.size:
            raise MarketError(503, "心愿提示格式错误")
        rows = []
        try:
            for tid, rid, iid, title, words in PROMPT.iter_unpack(raw):
                rows.append(
                    dict(
                        trade_id=tid,
                        rule_id=rid,
                        item_id=iid,
                        title=text(title),
                        keywords=text(words),
                    )
                )
        except ValueError as error:
            raise MarketError(503, "心愿提示文字格式错误") from error
        return {"prompts": rows}

    @app.post("/api/wish-prompts/{tid}/{rid}")
    async def resolve_wish(
        tid: ID, rid: ID, data: WishDecision, request: Request, s: S
    ):
        async def run():
            wire = struct.pack("!IIB", tid, rid, 1 if data.decision == "keep" else 2)
            try:
                reply = await s.peer.call(0x47, wire)
            except MarketError as error:
                if error.code == 2005:
                    raise MarketError(2005, "这条提示已按另一选择处理") from error
                raise
            if reply != wire:
                raise MarketError(503, "心愿选择的回执格式错误", uncertain=True)
            return {"trade_id": tid, "rule_id": rid, "decision": data.decision}

        return await mutate(request, s, run)
