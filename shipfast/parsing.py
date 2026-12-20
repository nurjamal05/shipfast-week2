"""T1–T3: parsing helpers. Rules: TASKS.md and DATASET.md.

Every function returns a value, returns None for an "empty" input, or raises ValueError.
None of them ever guesses.
"""
from __future__ import annotations

import datetime as dt
import re
from decimal import Decimal, InvalidOperation

TASHKENT_OFFSET = dt.timedelta(hours=5)  # UTC+5, no daylight saving

# ---------------------------------------------------------------------------
# T1 - money
# ---------------------------------------------------------------------------
_EMPTY_MONEY = {"", "-", "n/a", "na", "null", "none"}
_MONEY_TOKENS = re.compile(r"so'm|som|uzs|usd|kzt", re.IGNORECASE)
_TWO_PLACES = Decimal("0.01")


def _two_places(d: Decimal) -> Decimal:
    """Return d with exactly 2 decimals; ValueError if that would lose digits."""
    if not d.is_finite():
        raise ValueError(f"not a finite amount: {d!r}")
    q = d.quantize(_TWO_PLACES)
    if q != d:
        raise ValueError(f"more than 2 decimals: {d!r}")
    return q


def _grouped(int_part: str, sep: str) -> bool:
    """True if int_part is a valid thousands-grouped number: 1-3 digits, then groups of exactly 3."""
    groups = int_part.split(sep)
    return bool(re.fullmatch(r"\d{1,3}", groups[0])) and all(re.fullmatch(r"\d{3}", g) for g in groups[1:])


def parse_amount(value) -> Decimal | None:
    """T1. A money string (or int/Decimal) -> Decimal with exactly 2 decimals, None if empty, ValueError if invalid."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError(f"not an amount: {value!r}")
    if isinstance(value, (int, Decimal)):
        return _two_places(Decimal(value))
    if not isinstance(value, str):
        raise ValueError(f"not an amount: {value!r}")

    # "".join(split()) removes every kind of whitespace, including U+00A0, U+202F and U+2009.
    text = "".join(value.split())
    if text.lower() in _EMPTY_MONEY:
        return None

    text = text.replace("$", "")
    text = _MONEY_TOKENS.sub("", text)

    negative = text.startswith("-")
    if negative:
        text = text[1:]
    if not text or not re.fullmatch(r"[0-9.,]+", text):
        raise ValueError(f"not an amount: {value!r}")

    dots, commas = text.count("."), text.count(",")
    if dots and commas:
        # The separator that comes LAST is the decimal one, the other one groups thousands.
        dec_sep = "." if text.rfind(".") > text.rfind(",") else ","
        thou_sep = "," if dec_sep == "." else "."
        int_part, _, dec_part = text.rpartition(dec_sep)
        if not _grouped(int_part, thou_sep) or not re.fullmatch(r"\d{1,2}", dec_part):
            raise ValueError(f"not an amount: {value!r}")
        number = int_part.replace(thou_sep, "") + "." + dec_part
    elif dots or commas:
        sep = "." if dots else ","
        if text.count(sep) == 1:
            int_part, dec_part = text.split(sep)
            if re.fullmatch(r"\d+", int_part) and re.fullmatch(r"\d{1,2}", dec_part):
                number = int_part + "." + dec_part  # 12,50  12,5
            elif _grouped(int_part, sep) and re.fullmatch(r"\d{3}", dec_part):
                number = int_part + dec_part  # 125,000
            else:
                raise ValueError(f"not an amount: {value!r}")
        else:
            if not _grouped(text, sep):  # 1.250.000
                raise ValueError(f"not an amount: {value!r}")
            number = text.replace(sep, "")
    else:
        number = text  # plain digits

    try:
        result = _two_places(Decimal(number))
    except InvalidOperation as exc:
        raise ValueError(f"not an amount: {value!r}") from exc
    return -result if negative else result


# ---------------------------------------------------------------------------
# T2 - datetimes and dates
# ---------------------------------------------------------------------------
_TZ_PART = r"(?P<tz>Z|[+-]\d{2}:\d{2})?"
_TIME_PART = r"(?P<H>\d{2}):(?P<M>\d{2})(?::(?P<S>\d{2}))?"
_DT_PATTERNS = [
    # (regex, order of the date fields)
    (re.compile(rf"(?P<a>\d{{4}})-(?P<b>\d{{2}})-(?P<c>\d{{2}})[ T]{_TIME_PART}{_TZ_PART}"), ("Y", "m", "d")),
    (re.compile(rf"(?P<a>\d{{2}})\.(?P<b>\d{{2}})\.(?P<c>\d{{4}}) {_TIME_PART}{_TZ_PART}"), ("d", "m", "Y")),
    (re.compile(rf"(?P<a>\d{{2}})/(?P<b>\d{{2}})/(?P<c>\d{{4}}) {_TIME_PART}{_TZ_PART}"), ("m", "d", "Y")),
]
_EPOCH = re.compile(r"\d{9,11}")

_DATE_PATTERNS = [
    (re.compile(r"(?P<a>\d{4})-(?P<b>\d{2})-(?P<c>\d{2})"), ("Y", "m", "d")),
    (re.compile(r"(?P<a>\d{2})\.(?P<b>\d{2})\.(?P<c>\d{4})"), ("d", "m", "Y")),
    (re.compile(r"(?P<a>\d{2})/(?P<b>\d{2})/(?P<c>\d{4})"), ("m", "d", "Y")),
]


def _is_empty(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _fields(match: re.Match, order: tuple) -> dict:
    return {name: int(match.group(key)) for key, name in zip("abc", order)}


def _tz_offset(tz: str | None) -> dt.timedelta:
    """'Z' -> 0, '+03:00' -> 3 hours, None -> the Tashkent offset (i.e. already local)."""
    if tz is None:
        return TASHKENT_OFFSET
    if tz == "Z":
        return dt.timedelta(0)
    hours, minutes = int(tz[1:3]), int(tz[4:6])
    if minutes > 59 or hours > 23:
        raise ValueError(f"bad UTC offset: {tz!r}")
    delta = dt.timedelta(hours=hours, minutes=minutes)
    return delta if tz[0] == "+" else -delta


def parse_datetime(value) -> dt.datetime | None:
    """T2. Any supported timestamp -> NAIVE datetime in Tashkent local time (UTC+5). None if empty."""
    if _is_empty(value):
        return None
    if isinstance(value, dt.datetime):
        if value.tzinfo is None:
            return value
        return value.astimezone(dt.timezone.utc).replace(tzinfo=None) + TASHKENT_OFFSET
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if not isinstance(value, str):
        raise ValueError(f"not a datetime: {value!r}")

    text = value.strip()

    if _EPOCH.fullmatch(text):  # Unix seconds, UTC
        return dt.datetime(1970, 1, 1) + dt.timedelta(seconds=int(text)) + TASHKENT_OFFSET

    for pattern, order in _DT_PATTERNS:
        m = pattern.fullmatch(text)
        if not m:
            continue
        try:
            local = dt.datetime(**{
                {"Y": "year", "m": "month", "d": "day"}[k]: v for k, v in _fields(m, order).items()
            }, hour=int(m["H"]), minute=int(m["M"]), second=int(m["S"] or 0))
        except ValueError as exc:  # impossible date such as 31.11.2026
            raise ValueError(f"not a datetime: {value!r}") from exc
        if m["tz"] is None:
            return local  # already Tashkent local time
        # local holds the wall-clock time in the given zone: shift it to UTC, then to Tashkent
        return local - _tz_offset(m["tz"]) + TASHKENT_OFFSET
    raise ValueError(f"not a datetime: {value!r}")


def parse_date(value) -> dt.date | None:
    """T2. YYYY-MM-DD, DD.MM.YYYY or MM/DD/YYYY -> date. None if empty."""
    if _is_empty(value):
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if not isinstance(value, str):
        raise ValueError(f"not a date: {value!r}")
    text = value.strip()
    for pattern, order in _DATE_PATTERNS:
        m = pattern.fullmatch(text)
        if m:
            f = _fields(m, order)
            try:
                return dt.date(f["Y"], f["m"], f["d"])
            except ValueError as exc:
                raise ValueError(f"not a date: {value!r}") from exc
    raise ValueError(f"not a date: {value!r}")


# ---------------------------------------------------------------------------
# T3 - weight and phone
# ---------------------------------------------------------------------------
_WEIGHT = re.compile(r"(?P<num>\d+(?:[.,]\d+)?)\s*(?P<unit>kg|g)?", re.IGNORECASE)


def parse_weight(value) -> float | None:
    """T3. '1.5', '1,5', '2.25 kg', '1500g' -> kilograms rounded to 3 decimals. None if empty."""
    if _is_empty(value):
        return None
    if isinstance(value, bool):
        raise ValueError(f"not a weight: {value!r}")
    if isinstance(value, (int, float, Decimal)):
        number = float(value)
        if number != number or number in (float("inf"), float("-inf")):
            raise ValueError(f"not a weight: {value!r}")
        return round(number, 3)
    if not isinstance(value, str):
        raise ValueError(f"not a weight: {value!r}")
    m = _WEIGHT.fullmatch(value.strip())
    if not m:
        raise ValueError(f"not a weight: {value!r}")
    number = float(m["num"].replace(",", "."))
    if (m["unit"] or "kg").lower() == "g":
        number /= 1000
    return round(number, 3)


def normalize_phone(value) -> str | None:
    """T3. Any Uzbek phone spelling -> '+998XXXXXXXXX', or None if it isn't a valid Uzbek number."""
    if value is None:
        return None
    digits = "".join(ch for ch in str(value) if ch in "0123456789")
    if len(digits) == 12 and digits.startswith("998"):
        return "+" + digits
    if len(digits) == 9:
        return "+998" + digits
    if len(digits) == 10 and digits.startswith("8"):
        return "+998" + digits[-9:]
    return None
