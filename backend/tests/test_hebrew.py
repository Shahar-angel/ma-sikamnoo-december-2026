"""Spoken Hebrew in the mock engine: numbers, money, phones, times, delays. Unclear means None / one question, never a guess."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.agents import hebrew as h
from app.services.reminders import local_text

NOW = datetime(2026, 12, 2, 8, 0, tzinfo=timezone.utc)  # Wednesday 10:00 in Israel (winter time)


def val(text):
    found = h.amounts(h.tokens(text))
    assert len(found) == 1, found
    return found[0]["value"]


@pytest.mark.parametrize("text,expected", [
    ("100", 100), ("1,500", 1500), ("100.50", Decimal("100.50")), ("חמישים", 50), ("מאה", 100), ("מאתיים", 200),
    ("מאה חמישים", 150), ("מאה וחמישים", 150), ("מאה ועשרים", 120), ("מאה ועשר", 110), ("מאה וחמש", 105), ("שלוש מאות", 300),
    ("שלוש מאות חמישים", 350), ("שלוש מאות וחמישים", 350), ("תשע מאות תשעים ותשע", 999), ("אלף", 1000), ("אלפיים", 2000),
    ("אלף מאתיים", 1200), ("אלף ומאתיים", 1200), ("אלפיים וחמש מאות", 2500), ("שלושת אלפים", 3000), ("שלוש אלף", 3000),
    ("מאה אלף", 100000), ("שתיים עשרה", 12), ("שתים עשרה", 12), ("אחת עשרה", 11), ("חמש עשרה", 15), ("מאה וחמש עשרה", 115),
    ("עשרים ושלוש", 23), ("עשר", 10), ("שמונים", 80)])
def test_number_matrix(text, expected):
    assert val(text) == expected


@pytest.mark.parametrize("text", ["חמישים מאה", "מאה מאה", "עשרים עשרים", "אלף אלף", "עשרים ושלוש עשרה", "שלוש חמש", "מאה ושלוש מאות",
                                  "אלפים", "אלפיים אלפיים", "אחת מאות", "שני מאות", "100,50", "99999999999"])
def test_unclear_numbers_are_none(text):
    assert val(text) is None


def test_two_numbers_stay_two_and_currency_is_seen():
    f = h.amounts(h.tokens('חלק מאה, עבודה מאתיים. 50 ש"ח ו-₪70 ועוד שלוש מאות שקל'))
    assert [(a["value"], a["currency"]) for a in f] == [(100, False), (200, False), (50, True), (70, True), (300, True)]


@pytest.mark.parametrize("text,expected", [
    ('מאה שקל ועוד מע"מ', "add"), ('מאה שקל פלוס מע"מ', "add"), ('מאה בתוספת מע"מ', "add"), ('מאה שקל כולל מע"מ', "included"),
    ('מאה שקל בלי מע"מ', "none"), ("מאה שקל", None), ('מע"מ', None)])
def test_vat_flag(text, expected):
    assert h.vat(h.tokens(text)) == expected


@pytest.mark.parametrize("text,expected", [
    ("אפס חמש אפס אחת שתיים שלוש ארבע חמש שש שבע", "050-1234567"), ("אפס חמש שתיים, שמונה שבע שש חמש ארבע שלוש שתיים", "052-8765432"),
    ("אפס שתיים שלוש ארבע חמש שש שבע שמונה תשע", "02-3456789"), ("טלפון 0501234567", "050-1234567"),
    ("אפס חמש אפס… הרצל 10", None), ("אפס חמש אפס אחת שתיים", None), ("אחת שתיים שלוש ארבע חמש שש שבע שמונה תשע", None),
    ("אפס חמש אפס אחת שתיים שלוש ארבע חמש שש שבע שמונה", None), ("בלי מספר", None)])
def test_spoken_phone(text, expected):
    assert h.phone_from_speech(h.tokens(text)) == expected


def local(utc):
    return h.to_local(utc).strftime("%Y-%m-%d %H:%M")


@pytest.mark.parametrize("text,expected", [
    ("אבוא מחר בעשר", "2026-12-03 10:00"), ("מחר ב-10", "2026-12-03 10:00"), ("מחר בתשע וחצי", "2026-12-03 09:30"),
    ("מחר בתשע ורבע", "2026-12-03 09:15"), ("יום חמישי בתשע", "2026-12-03 09:00"), ("ביום שישי בבוקר בשמונה", "2026-12-04 08:00"),
    ("היום בשתיים עשרה", "2026-12-02 12:00"), ("מחרתיים בארבע", "2026-12-04 16:00"), ("מחר בשש בערב", "2026-12-03 18:00"),
    ("מחר ב-14:30", "2026-12-03 14:30"), ("מחר בשעה 9", "2026-12-03 09:00"), ("מחר בעשר וארבעים דקות", "2026-12-03 10:40"),
    ("מחר ב-16", "2026-12-03 16:00"), ("יום רביעי בעשר", "2026-12-09 10:00"), ("היום בשתים עשרה וחצי", "2026-12-02 12:30"),
    ("מחר בעשר בבוקר", "2026-12-03 10:00"), ("מחר בשמונה בערב", "2026-12-03 20:00")])
def test_when(text, expected):
    got, q = h.parse_when(text, NOW)
    assert q is None and got is not None and local(got) == expected and got.utcoffset() == timedelta(0)


@pytest.mark.parametrize("text,question", [
    ("מחר", h.HOUR_QUESTION), ("בעשר", h.DAY_QUESTION), ("מחר בשבע", "בשבע בבוקר או בערב?"), ("מחר בעשר ועשרים", h.HOUR_QUESTION),
    ("מחר ב-25", h.HOUR_QUESTION), ("מחר בעשר ושלוש", h.HOUR_QUESTION), ("מחר בעשר ושישים דקות", h.HOUR_QUESTION),
    ("היום בתשע", "המועד כבר עבר או אינו קיים. מתי?"), ("מחר ב-12:75", h.HOUR_QUESTION)])
def test_when_unclear_is_one_question(text, question):
    assert h.parse_when(text, NOW) == (None, question)


@pytest.mark.parametrize("text", ["נזילה מתחת לכיור", "הרצל 10", "אני מאחר בעשר דקות", "בעוד עשר דקות", ""])
def test_no_moment_in_text(text):
    assert h.parse_when(text, NOW) == (None, None)


def test_israel_time_matches_the_reminder_helper_across_the_clock_changes():
    probe = datetime(2026, 3, 1, tzinfo=timezone.utc)
    for hours in range(0, 24 * 365, 7):
        d = probe + timedelta(hours=hours)
        assert h.to_local(d).strftime("%d.%m.%Y %H:%M") == local_text(d), d
    # summer time: the same wall clock is an hour earlier in UTC
    summer = datetime(2026, 7, 1, 8, 0, tzinfo=timezone.utc)
    got, _ = h.parse_when("מחר בעשר", summer)
    assert got == datetime(2026, 7, 2, 7, 0, tzinfo=timezone.utc)
    # the hour that does not exist (27.3.2026 02:30 local) and the weekday rule across the change
    assert h.from_local(datetime(2026, 3, 27, 2, 30)) is None
    assert h.from_local(datetime(2026, 10, 25, 1, 30)) is not None


@pytest.mark.parametrize("text,minutes", [
    ("אני מאחר ברבע שעה", 15), ("אני מאחר בעשר דקות", 10), ("אני מאחר בחצי שעה", 30), ("אני מאחר בשעה", 60), ("אני מאחר בשעתיים", 120),
    ("אני מאחר 20 דקות", 20), ("אני מאחר בשלושת רבעי שעה", 45), ("אאחר בעשרים וחמש דקות", 25), ("אני מאחר בשעתיים", 120),
    ("אני מתאחר בשלוש שעות", 180), ("מאחר בדקה", None), ("אני מגיע בעשר דקות", None), ("אני מאחר", None), ("אני מאחר בעשר ושתיים דקות", None),
    ("אני מאחר באלף דקות", None)])
def test_delay(text, minutes):
    assert h.parse_delay(text) == minutes


def test_l6_only_ascii_digits_count():
    assert h.phone_from_speech(h.tokens("٠٥٠١٢٣٤٥٦٧")) is None
    assert h.phone_from_speech(h.tokens("０５０１２３４５６７")) is None
    assert h.amounts(h.tokens("٥٠ ₪")) == [] or all(a["value"] is None or str(a["value"]).isascii() for a in h.amounts(h.tokens("٥٠ ₪")))
