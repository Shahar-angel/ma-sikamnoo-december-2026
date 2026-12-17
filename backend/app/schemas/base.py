from datetime import datetime
from decimal import Decimal
from typing import Annotated, ClassVar
from uuid import UUID

from annotated_types import Gt
from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, StringConstraints, model_validator
import re

_LINE_BAD = re.compile(r"[\x00-\x1f\x7f]")
_BLOCK_BAD = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")  # newline and tab allowed


def _check(bad):
    def f(v: str) -> str:
        if bad.search(v):
            raise ValueError("control characters")
        return v
    return f


def Line(max_len: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=max_len), AfterValidator(_check(_LINE_BAD))]


def Block(max_len: int):
    return Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=max_len), AfterValidator(_check(_BLOCK_BAD))]


Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\+?[0-9][0-9 ()\-]{5,29}$")]
def _ascii(v: str) -> str:
    if not v.isascii():  # an e-mail is Latin letters only: never a Hebrew word that a recognizer put in
        raise ValueError("ascii")
    return v


Email = Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$"),
                  AfterValidator(_check(_LINE_BAD))]
EmailEn = Annotated[Email, AfterValidator(_ascii)]  # the profile's own addresses: Latin only (a customer's address stays as typed)

_URL = re.compile(r"^https?://[^\s<>\"/?#:@.]+(\.[^\s<>\"/?#:@.]+)+(:[0-9]{1,5})?([/?#][^\s<>\"]*)?$")  # the same rule as the profiles check constraint


def _url(v):
    if not isinstance(v, str):
        raise ValueError("url")
    v = v.strip()
    if v and "://" not in v:
        v = "https://" + v  # "example.co.il" is accepted as typed
    if len(v) > 200 or not _URL.match(v):  # http and https only: no javascript:, data:, mailto:
        raise ValueError("url")
    return v


Url = Annotated[str, BeforeValidator(_url)]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Patch(In):
    nullable: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _not_empty_or_null(self):
        if not self.model_fields_set:
            raise ValueError("empty patch")
        if any(getattr(self, k) is None and k not in self.nullable for k in self.model_fields_set):
            raise ValueError("null not allowed")
        return self

    def changes(self) -> dict:
        return self.model_dump(exclude_unset=True, mode="json")


class Stamped(BaseModel):
    id: UUID
    created_at: datetime
    updated_at: datetime


# Money: Decimal with at most 2 places, 0..9999999999.99 (numeric(12,2)). Floats never get in.
_CENT, _MAX_MONEY = Decimal("0.01"), Decimal("9999999999.99")


def _money(v):
    if isinstance(v, bool) or isinstance(v, float):
        raise ValueError("amount")
    if isinstance(v, str):
        if not re.fullmatch(r"[0-9]{1,10}(\.[0-9]{1,2})?", v):  # no sign, exponent, NaN, Infinity
            raise ValueError("amount")
        v = Decimal(v)
    elif isinstance(v, int):
        v = Decimal(v)
    if not isinstance(v, Decimal) or not v.is_finite() or v.is_signed() or v.as_tuple().exponent < -2 or v > _MAX_MONEY:
        raise ValueError("amount")
    return v.quantize(_CENT)


Money = Annotated[Decimal, BeforeValidator(_money)]
MoneyPositive = Annotated[Money, Gt(0)]
MoneyOut = Annotated[Decimal, BeforeValidator(lambda v: Decimal(str(v)).quantize(_CENT))]
MoneyOutOpt = Annotated[Decimal | None, BeforeValidator(lambda v: None if v is None else Decimal(str(v)).quantize(_CENT))]
