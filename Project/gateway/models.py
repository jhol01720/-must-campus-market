"""Validated request bodies accepted by the campus and course gateways."""

import struct
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .protocol import field


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Login(Input):
    username: str = Field(pattern=r"^[A-Za-z0-9_-]{1,15}$")
    password: str = Field(pattern=r"^[!-~]{1,31}$")


class Nickname(Input):
    username: str = Field(pattern=r"^[A-Za-z0-9_-]{1,15}$")


class Registration(Login):
    password: str = Field(pattern=r"^[!-~]{8,31}$")


class PasswordLogin(Input):
    email: str = Field(max_length=128)
    password: str = Field(min_length=1, max_length=128)


class ChangePassword(Input):
    current_password: str | None = Field(default=None, max_length=128)
    password: str = Field(min_length=8, max_length=128)


class Challenge(Input):
    email: str = Field(max_length=128)
    username: str = Field(default="", max_length=15)
    purpose: Literal["login", "register", "reset", "staff"]


class CodeInput(Input):
    challenge_id: str = Field(min_length=16, max_length=64)
    code: str = Field(pattern=r"^[0-9]{6}$")


class Verify(CodeInput):
    purpose: Literal["login", "register", "staff"]
    password: str | None = Field(default=None, min_length=8, max_length=128)


class ResetPassword(CodeInput):
    purpose: Literal["reset"]
    password: str = Field(min_length=8, max_length=128)


class Refs(Input):
    images: list[str] = Field(default_factory=list, max_length=3)


ItemCity = Literal["macau", "zhuhai", "macau_campus", "macau_offcampus"]
# Positional public area codes in catalog, order snapshots and publication receipts.
ITEM_CITIES = ("unspecified", "macau", "zhuhai", "macau_campus", "macau_offcampus")


ItemCategory = Literal["book", "electric", "other", "digital", "daily", "clothing", "sports", "hobby"]
ITEM_CATEGORIES = (None, "book", "electric", "other", "digital", "daily", "clothing", "sports", "hobby")


class Post(Refs):
    declarations: dict[str, Literal["actual","illustration","ai"]] | None = None
    city: ItemCity | None = None
    category: ItemCategory | None = None

    def campus_body(self):
        body = self.wire_body()
        if self.declarations is None:
            return body  # Existing Web/CLI payload and durable receipts.
        if not self.images or set(self.images) != set(self.declarations):
            raise ValueError("请逐项选择媒体声明")
        codes = {"actual":1, "illustration":2, "ai":3}
        return body + bytes(codes[self.declarations[r]] for r in self.images).ljust(3, bytes(1))

    title: str
    description: str = ""
    pricing_mode: Literal["fixed", "expected", "unpriced"] = "fixed"
    price_cents: int | None = Field(default=None, ge=1, le=9999999)
    price_max_cents: int | None = Field(default=None, ge=1, le=9999999)

    def wire_price(self):
        low, high = self.price_cents, self.price_max_cents
        if self.pricing_mode == "unpriced":
            if low is not None or high is not None:
                raise ValueError("暂不标价时请留空金额")
            return 0, 0
        if low is None:
            raise ValueError("请填写价格")
        if self.pricing_mode == "fixed" and high is not None:
            raise ValueError("标价出售只接受一个金额")
        if high is not None and high < low:
            raise ValueError("期望区间的下限不能高于上限")
        return low, (high or low) if self.pricing_mode == "expected" else 0

    def wire_body(self):
        low, high = self.wire_price()
        body = (
            field(self.title, 64, False)
            + field(self.description, 256)
            + struct.pack("!IB", low, len(self.images))
            + b"".join(field(ref, 33) for ref in self.images)
            + bytes(33 * (3 - len(self.images)))
        )
        if self.pricing_mode != "fixed":
            body += struct.pack("!I", high)
        return body

    @field_validator("title")
    @classmethod
    def check_title(cls, v):
        field(v, 64, False)
        return v

    @field_validator("description")
    @classmethod
    def check_desc(cls, v):
        field(v, 256)
        return v


class EditItem(Post):
    version: int = Field(ge=0, le=0xFFFFFFFF)


class CaseDecision(Input):
    version: int = Field(ge=1, le=0xFFFFFFFF)
    note: str = Field(min_length=1, max_length=1000)


class CaseAction(Input):
    action: Literal["open", "propose", "agree", "resolve", "escalate", "return"]
    version: int = Field(ge=0, le=0xFFFFFFFF)
    note: str = ""


class Attachment(Input):
    ref: str = Field(pattern=r"^[a-f0-9]{32}$")


class MessageText(Input):
    text: str


class Price(Input):
    price_cents: int = Field(ge=1, le=9999999)


class TermsVersion(Input):
    version: int = Field(default=0, ge=0, le=0xFFFFFFFF)


class RevisedPrice(Price):
    version: int = Field(ge=0, le=0xFFFFFFFF)


class WishInput(Input):
    keywords: str
    max_price: int = Field(default=0, ge=0, le=9999999)

    @field_validator("keywords")
    @classmethod
    def check_words(cls, v):
        v = " ".join(v.split())
        field(v, 64, False)
        return v


class Enable(Input):
    enabled: bool


class Identify(Refs):
    draft_id: str = Field(min_length=1, max_length=64)
    version: int = Field(ge=0)
