"""Every start screen x main action x "the target is the one on screen / another one / not said": the wrong-screen class, generated."""
from missions import P, add, cancelled, cust, estimate, live, message, money, moved, new_job, note, phone, sent, upd, visit

GENERAL = ("home", "customers", "open", "appointments", "profile")
# action: (customer screen of the target, job screen of the target, what is said with the name, without it, expected, plan)
ACTIONS = {
    "cancel_visit": ("ap", "leak", "תבטל את הביקור של אבי פרץ ביום שלישי", "תבטל את הביקור ביום שלישי", [cancelled("leak1")], P("cancel_visit", "leak1")),
    "move_visit": ("ap", "leak", "תזיז את הביקור של אבי פרץ ביום רביעי בתשע", "תזיז את הביקור ביום רביעי בתשע",
                   moved("leak1", "2027-01-06 09:00"), P("move_visit", "leak1", starts_at="2027-01-06 09:00")),
    "schedule_visit": ("gs", "drain", "תקבע ביקור לגיא סלע ביום שלישי בעשר", "תקבע ביקור ביום שלישי בעשר",
                       [visit("drain", "2027-01-05 10:00")], P("schedule_visit", "drain", starts_at="2027-01-05 10:00")),
    "update_customer": ("gs", "drain", "תעדכן לגיא סלע טלפון 052-1231231", "תעדכן טלפון 052-1231231",
                        [cust("gs", phone=phone("052-1231231"))], P("update_customer", "gs", phone="052-1231231")),
    "open_job": ("ns", "closet", "תפתח עבודה לנועה שחר, החלפת שקע", "תפתח עבודה חדשה, החלפת שקע", [new_job("ns", "שקע")], P("open_job", "ns", title="החלפת שקע")),
    "draft_estimate": ("gs", "drain", "הצעה לגיא סלע, ארבע מאות עבודה", "הצעה, ארבע מאות עבודה", [estimate("drain", "400")],
                       P("draft_estimate", "drain", items=[{"kind": "labor", "description": "עבודה", "amount": "400"}])),
    "record_note": ("ym", "ac", "תרשום אצל יוסי מזרחי להביא גז", "תרשום להביא גז", [note("ac", "גז")], P("record_note", "ac", text="להביא גז")),
    "send_estimate": ("dk", "tap", "תשלח את ההצעה לדנה כהן", "תשלח את ההצעה", sent("tap"), P("send_estimate", "tap")),
}
OTHER = ("ml", "shutter")  # the screen of somebody else


def cell(action, screen, kind, lines, want, plan, about=(), **kw):
    add(f"M-{action}-{screen.replace(':', '-')}-{kind.replace(', ', '-').replace(' ', '-')}", action, f"matrix: {kind}", screen, f"{action}: {lines.split(' | ')[0]}", lines, want,
        about=about, plan=[plan], **kw)


for action, (customer, jobkey, named, unnamed, want, plan) in ACTIONS.items():
    said, press = named + " | @press", unnamed + " | @press"
    for screen, other in ((f"customer:{customer}", f"customer:{OTHER[0]}"), (f"job:{jobkey}", f"job:{OTHER[1]}")):
        cell(action, screen, "on screen", said, want, plan)
        cell(action, other, "another one", said, want, plan)
        cell(action, screen, "not said", press, want, plan)
    for screen in GENERAL:
        cell(action, screen, "named", said, want, plan)
        name = {"ap": "אבי פרץ", "gs": "גיא סלע", "ns": "נועה שחר", "ym": "יוסי מזרחי", "dk": "דנה כהן"}[customer]
        cell(action, screen, "not said, asks", f"{unnamed} | אצל {name} | @press", want, plan, ask_first=True)

# ---- what was sent and waits for an answer: every screen it may be asked about from
WAITING = {  # action: (what is said with the name, without it, expected)
    "cancel_change": ("תבטל את התוספת ששלחתי למשה לוי", "תבטל את התוספת ששלחתי", [upd("change_requests", "shutter", status="cancelled")]),
    "update_change": ("תעדכן את התוספת של משה לוי לשלוש מאות", "תעדכן את התוספת ששלחתי לשלוש מאות",
                      [live("change_requests", "shutter", subtotal=money("300")), message("change", "shutter", may=True)]),
    "withdraw_estimate": ("תבטל את ההצעה ששלחתי למשה לוי", "תבטל את ההצעה ששלחתי", [upd("work_agreements", "paint", status="superseded", _optional=("withdrawn_at",))]),
}
for action, (named, unnamed, want) in WAITING.items():
    jobkey = want[0]["key"]
    for screen in ("home", "customers", "appointments", "customer:ml", f"job:{jobkey}", "customer:dk", "job:roof"):
        # one such thing waits in the whole account, so no name is needed; on somebody else's screen the name is said
        elsewhere = screen.endswith((":dk", ":roof"))
        said = named if elsewhere else unnamed
        if not elsewhere and ":" not in screen:
            said += " | של משה לוי"  # the server may ask whose, before anything is cancelled
        cell(action, screen, "waiting, named" if elsewhere else "waiting, not named", said + " | @press", want, P(action, jobkey, **({"items": [{"kind": "part", "description": "מנוע לתריס", "amount": "300"}]} if action == "update_change" else {})))
