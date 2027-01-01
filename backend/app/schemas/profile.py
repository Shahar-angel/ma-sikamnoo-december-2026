from typing import Literal

from app.schemas.base import Email, EmailEn, In, Line, Phone, Stamped, Url


class ProfileIn(In):
    full_name: Line(120)
    phone: Phone | None = None
    business_name: Line(120) | None = None
    vat_mode: Literal["add", "exempt"] | None = None  # None = leave as is (the voice flow does not send it)
    diagnosis_enabled: bool | None = None  # None = leave as is (the voice flow does not send it)
    notifications: bool | None = None  # the one notification choice for the account; None = leave as is
    a11y_contact_name: Line(120) | None = None  # accessibility contact: the full form requires all three, a partial save (voice) leaves them as they are
    a11y_contact_phone: Phone | None = None
    a11y_contact_email: EmailEn | None = None
    website: Url | None = None  # optional; unlike the others a sent null CLEARS it (the form sends null for an empty box), an omitted key leaves it as is
    owner_email: EmailEn | None = None  # the owner's own address, same rule


class ProfileOut(Stamped):
    full_name: str
    phone: str | None
    business_name: str | None
    vat_mode: str = "add"
    diagnosis_enabled: bool = False
    notifications: bool | None = None  # None = not asked yet
    a11y_contact_name: str | None = None
    a11y_contact_phone: str | None = None
    a11y_contact_email: str | None = None
    website: str | None = None
    owner_email: str | None = None
    missing: list[dict] = []  # services/missing.py
