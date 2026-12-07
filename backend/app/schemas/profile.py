from typing import Literal

from app.schemas.base import In, Line, Phone, Stamped


class ProfileIn(In):
    full_name: Line(120)
    phone: Phone | None = None
    business_name: Line(120) | None = None
    vat_mode: Literal["add", "exempt"] | None = None  # None = leave as is (the voice flow does not send it)


class ProfileOut(Stamped):
    full_name: str
    phone: str | None
    business_name: str | None
    vat_mode: str = "add"
