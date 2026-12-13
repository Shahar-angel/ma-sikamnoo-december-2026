"""Every message to a customer opens with who is writing and ends with the professional's phone, all from the saved profile.
An empty part is left out and the sentence never breaks: no name = no "כאן" sentence at all; no business = "כאן דני."."""


async def profile_flags(sb) -> dict:
    """The saved profile's two switches that the SERVER enforces (RLS: the caller's own row); no profile yet = the defaults."""
    rows = await sb.select("profiles", {"select": "vat_mode,diagnosis_enabled"})
    return {"vat_mode": "add", "diagnosis_enabled": True, **(rows[0] if rows else {})}


def opening(customer: str, full_name: str | None, business: str | None) -> str:
    from app.services.reminders import clean  # here, not at the top: reminders imports this module
    name, biz = clean(full_name), clean(business)
    who = f" כאן {name}{' מ' + ('-' if biz[:1].isascii() else '') + biz if biz else ''}." if name else ""
    return f"שלום {customer},{who}"


def wrap(body: str, customer: str, profile: dict | None) -> str:
    p = profile or {}
    phone = (p.get("phone") or "").strip()
    return f"{opening(customer, p.get('full_name'), p.get('business_name'))} {body}" + (f"\nטלפון: {phone}" if phone else "")
