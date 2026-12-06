import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from app.domain.invoice_privacy import INVOICE_NUMBER, redact_text

_PLAIN = re.compile(r"[0-9]+(?:[.,][0-9]+)?\Z")
_GROUPED_TR = re.compile(r"[1-9][0-9]{0,2}(?:\.[0-9]{3})+,[0-9]+\Z")
_UNITS = {
    "ad": "adet", "adt": "adet", "adet": "adet", "pcs": "adet", "piece": "adet", "c62": "adet",
    "kg": "kg", "kgm": "kg", "kilogram": "kg", "g": "g", "gr": "g", "gram": "g",
    "l": "L", "lt": "L", "ltr": "L", "litre": "L", "ml": "mL",
    "koli": "koli", "kutu": "kutu", "paket": "paket", "kasa": "kasa",
    "şişe": "şişe", "viyol": "viyol", "çuval": "çuval", "blok": "blok",
    "teneke": "teneke", "rulo": "rulo", "metre": "m", "m": "m", "m²": "m²",
    "çift": "çift", "takım": "takım", "kavanoz": "kavanoz", "top": "top",
}
_CURRENCIES = {"₺": "TRY", "TL": "TRY", "TRY": "TRY", "USD": "USD", "EUR": "EUR", "GBP": "GBP"}


def normalize_currency(value: object) -> str | None:
    return _CURRENCIES.get(value.strip().upper()) if isinstance(value, str) else None


def normalize_unit(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    return _UNITS.get(value.strip().translate(str.maketrans("Iİ", "ıi")).casefold())


def invoice_number(value: object) -> str | None:
    if isinstance(value, str) and INVOICE_NUMBER.fullmatch(value.strip()):
        return value.strip()
    return None


def invoice_date(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    for pattern in ("%d.%m.%Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            parsed = datetime.strptime(text, pattern).date()
            if date(1900, 1, 1) <= parsed <= date(2100, 12, 31):
                return parsed.strftime("%d.%m.%Y")
        except ValueError:
            pass
    return None


def safe_label(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    clean, masked = redact_text(value)
    if masked or len(clean) > 300 or "\n" in clean:
        return None
    return clean or None


def invoice_number_value(value: object, *, precision: int, positive: bool = False) -> float | None:
    """Parse a single number, rejecting guessed ranges, units and ambiguous separators."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    if isinstance(value, str):
        value = value.strip()
        if _GROUPED_TR.fullmatch(value):
            value = value.replace(".", "").replace(",", ".")
        elif not _PLAIN.fullmatch(value):
            return None
        elif re.fullmatch(r"[1-9][0-9]{0,2}\.[0-9]{3}", value):
            # "1.200" may mean one thousand two hundred or one point two.
            return None
        else:
            value = value.replace(",", ".")
    try:
        result = Decimal(str(value))
        if (
            not result.is_finite() or result < 0 or (positive and result == 0)
            or result > Decimal("1e12") or result != result.quantize(Decimal(1).scaleb(-precision))
        ):
            return None
    except InvalidOperation:
        return None
    return float(result)
