from app.schemas.base import Email, In, Line, Patch, Phone, Stamped


class CustomerIn(In):
    full_name: Line(120)
    phone: Phone
    email: Email | None = None
    address: Line(300)


class CustomerPatch(Patch):
    nullable = frozenset({"email"})
    full_name: Line(120) | None = None
    phone: Phone | None = None
    email: Email | None = None
    address: Line(300) | None = None


class CustomerOut(Stamped):
    full_name: str
    phone: str
    email: str | None
    address: str
