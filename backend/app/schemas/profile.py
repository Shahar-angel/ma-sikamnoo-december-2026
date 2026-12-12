from typing import Literal

from app.schemas.base import Email, In, Line, Phone, Stamped


class ProfileIn(In):
    full_name: Line(120)
    phone: Phone | None = None
    business_name: Line(120) | None = None
    vat_mode: Literal["add", "exempt"] | None = None  # None = leave as is (the voice flow does not send it)
    diagnosis_enabled: bool | None = None  # None = leave as is (the voice flow does not send it)
    a11y_contact_name: Line(120) | None = None  # accessibility contact: the full form requires all three, a partial save (voice) leaves them as they are
    a11y_contact_phone: Phone | None = None
    a11y_contact_email: Email | None = None


class ProfileOut(Stamped):
    full_name: str
    phone: str | None
    business_name: str | None
    vat_mode: str = "add"
    diagnosis_enabled: bool = True
    a11y_contact_name: str | None = None
    a11y_contact_phone: str | None = None
    a11y_contact_email: str | None = None
