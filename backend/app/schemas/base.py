from datetime import datetime
from typing import Annotated, ClassVar
from uuid import UUID

from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints, model_validator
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
Email = Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")]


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
