import datetime as dt
from decimal import Decimal

import pytest

from shipfast.parsing import normalize_phone, parse_amount, parse_date, parse_datetime, parse_weight


@pytest.mark.parametrize("text,expected", [
    ("125 000", "125000.00"), ("1,250.50", "1250.50"), ("1.250,50", "1250.50"), ("$12.50", "12.50"),
    ("98 000 so'm", "98000.00"), ("98\u00a0000\u202fUZS", "98000.00"), ("12,5", "12.50"), ("12,50", "12.50"), ("12.345", "12345.00"),
    ("125,000", "125000.00"), ("1.250.000", "1250000.00"), ("1,250,000", "1250000.00"), ("-12.50", "-12.50"),
    ("-$5", "-5.00"), ("1500", "1500.00"), ("12.00", "12.00"), ("1 250 SOM", "1250.00"), (5, "5.00"),
    (Decimal("7.5"), "7.50"),
])
def test_amount_ok(text, expected):
    assert parse_amount(text) == Decimal(expected)
    assert parse_amount(text).as_tuple().exponent == -2


@pytest.mark.parametrize("text", [None, "", "  ", "-", "N/A", "na", "NULL", "None"])
def test_amount_empty(text):
    assert parse_amount(text) is None


@pytest.mark.parametrize("text", ["abc", "12,345.678", "1,25,000", "1.2.3.4", "12.", "1,2,3", "$", "UZS",
                                  "1 000,5,5", "12-3", "--5", "1.250,505", "1,250.50.5"])
def test_amount_bad(text):
    with pytest.raises(ValueError):
        parse_amount(text)


@pytest.mark.parametrize("text,expected", [
    ("2026-11-03 14:22", dt.datetime(2026, 11, 3, 14, 22)),
    ("2026-11-03T14:22:05", dt.datetime(2026, 11, 3, 14, 22, 5)),
    ("03.11.2026 14:22", dt.datetime(2026, 11, 3, 14, 22)),
    ("11/03/2026 14:22:09", dt.datetime(2026, 11, 3, 14, 22, 9)),
    ("2026-11-03T09:22:05Z", dt.datetime(2026, 11, 3, 14, 22, 5)),
    ("2026-11-03T12:22:05+03:00", dt.datetime(2026, 11, 3, 14, 22, 5)),
    ("2026-11-03T14:22:05+05:00", dt.datetime(2026, 11, 3, 14, 22, 5)),
    ("2026-11-03T23:00:00Z", dt.datetime(2026, 11, 4, 4, 0)),
    ("1795879181", None),
    ("  2026-11-03 14:22  ", dt.datetime(2026, 11, 3, 14, 22)),
])
def test_datetime_ok(text, expected):
    got = parse_datetime(text)
    assert got.tzinfo is None
    if expected is None:  # epoch seconds are UTC; Tashkent is +5h
        expected = dt.datetime(1970, 1, 1) + dt.timedelta(seconds=1795879181, hours=5)
    assert got == expected


@pytest.mark.parametrize("text", ["31.11.2026 10:00", "2026-11-03", "03.11.2026", "yesterday", "13/13/2026 10:00",
                                  "2026-11-03 25:00", "12345678", "2026-11-03T10:00:00+25:00"])
def test_datetime_bad(text):
    with pytest.raises(ValueError):
        parse_datetime(text)


def test_datetime_empty():
    assert parse_datetime(None) is None and parse_datetime("  ") is None


def test_date():
    assert parse_date("2026-11-05") == dt.date(2026, 11, 5)
    assert parse_date("05.11.2026") == dt.date(2026, 11, 5)
    assert parse_date("11/05/2026") == dt.date(2026, 11, 5)
    assert parse_date("") is None and parse_date(None) is None
    for bad in ["2026-13-01", "31.11.2026", "5.11.2026", "2026-11-05 10:00"]:
        with pytest.raises(ValueError):
            parse_date(bad)


@pytest.mark.parametrize("text,expected", [
    ("1.5", 1.5), ("1,5", 1.5), ("2.25 kg", 2.25), ("1500g", 1.5), ("0.7KG", 0.7), ("1500 G", 1.5),
    ("3", 3.0), ("11361g", 11.361), ("1234.5678", 1234.568),
])
def test_weight_ok(text, expected):
    assert parse_weight(text) == expected


def test_weight_other():
    assert parse_weight("") is None and parse_weight(None) is None
    for bad in ["abc", "1.5 lb", "kg", "1.2.3", "-2", "1 500"]:
        with pytest.raises(ValueError):
            parse_weight(bad)


@pytest.mark.parametrize("text,expected", [
    ("+998 90 123 45 67", "+998901234567"), ("90-123-45-67", "+998901234567"), ("8 90 123-45-67", "+998901234567"),
    ("(93) 883 1834", "+998938831834"), ("998904086339", "+998904086339"),
])
def test_phone_ok(text, expected):
    assert normalize_phone(text) == expected


@pytest.mark.parametrize("text", ["n/a", "", None, "12345", "+7 701 123 45 67", "99890123456", "7 90 123 45 67 8"])
def test_phone_bad(text):
    assert normalize_phone(text) is None
