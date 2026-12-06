"""Conservative Turkish commercial terms from an already-produced transcript."""

import re
from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field

from app.industrial.glimmer import Extraction

STOCK_FIELDS = ("stockQuantity", "stockUnit")
DELIVERY_FIELDS = ("deliveryDays", "deliveryDayType")
EXTRA_FIELDS = (*STOCK_FIELDS, *DELIVERY_FIELDS)
UNIT = r"adet|kg|kilogram|gram|g|metre|m|milimetre|mm"
UNIT_ALIASES = {"kilogram": "kg", "gram": "g", "metre": "m", "milimetre": "mm"}
CURRENCIES = {
    "tl": "TRY",
    "lira": "TRY",
    "türk lirası": "TRY",
    "euro": "EUR",
    "avro": "EUR",
    "dolar": "USD",
}
ONES = dict(
    zip(
        ["bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"],
        range(1, 10),
        strict=True,
    )
)
TENS = dict(
    zip(
        ["on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"],
        range(10, 100, 10),
        strict=True,
    )
)
MONTHS = dict(
    zip(
        [
            "ocak",
            "şubat",
            "mart",
            "nisan",
            "mayıs",
            "haziran",
            "temmuz",
            "ağustos",
            "eylül",
            "ekim",
            "kasım",
            "aralık",
        ],
        range(1, 13),
        strict=True,
    )
)
IGNORABLE = {
    "merhaba",
    "selam",
    "iyi günler",
    "teşekkürler",
    "teşekkür ederim",
    "teklifimiz şöyle",
}
CLAUSE = re.compile(
    r"[;!?…\n]+|[.,](?![0-9])|\s+ve\s+(?=(?:miktar|sipariş|stok|mevcut|birim|teslim|ödeme|vade|ürün|parça)\b)"
)


class VoiceExtraction(Extraction):
    stockQuantity: (
        Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=4)] | None
    ) = None
    stockUnit: Literal["adet", "kg", "g", "m", "mm"] | None = None
    deliveryDays: Annotated[int, Field(ge=0, le=730, strict=True)] | None = None
    deliveryDayType: Literal["business", "calendar"] | None = None


def under_thousand(tokens: list[str]) -> int:
    value = 0
    if "yüz" in tokens:
        i = tokens.index("yüz")
        prefix = tokens[:i]
        if prefix and (len(prefix) != 1 or ONES.get(prefix[0], 0) < 2):
            raise ValueError("ambiguous_number")
        value = (ONES[prefix[0]] if prefix else 1) * 100
        tokens = tokens[i + 1 :]
    if tokens and tokens[0] in TENS:
        value += TENS[tokens[0]]
        tokens = tokens[1:]
    if tokens:
        if len(tokens) != 1 or tokens[0] not in ONES:
            raise ValueError("ambiguous_number")
        value += ONES[tokens[0]]
    return value


def turkish_integer(value: str) -> int:
    if re.fullmatch(r"[0-9]{1,10}|[1-9][0-9]{0,2}(?:\.[0-9]{3}){1,3}", value):
        return int(value.replace(".", ""))
    if value == "sıfır":
        return 0
    remaining = value.split()
    total = 0
    for scale, factor in (("milyon", 1_000_000), ("bin", 1000)):
        if scale in remaining:
            i = remaining.index(scale)
            group = under_thousand(remaining[:i]) if i else int(scale == "bin")
            if not group:
                raise ValueError("ambiguous_number")
            total += factor * group
            remaining = remaining[i + 1 :]
    total += under_thousand(remaining)
    if total == 0:
        raise ValueError("ambiguous_number")
    return total


def quantity(value: str) -> str:
    if match := re.fullmatch(r"(.+),([0-9]{1,4})", value):
        return f"{turkish_integer(match[1])},{match[2]}"
    return str(turkish_integer(value))


def spoken_date(value: str) -> str:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        return date.fromisoformat(value).isoformat()
    match = re.fullmatch(r"(.+) (" + "|".join(MONTHS) + r") (.+)", value)
    if match is None:
        raise ValueError("ambiguous_delivery")
    return date(
        turkish_integer(match[3]), MONTHS[match[2]], turkish_integer(match[1])
    ).isoformat()


def terms(sentence: str) -> tuple[str, dict[str, object]]:
    if match := re.fullmatch(r"(?:ödeme vadesi|vade) (.+) gün(?:dür)?", sentence):
        return "payment", {"paymentDays": turkish_integer(match[1])}
    if match := re.fullmatch(r"payment is due in (thirty|[0-9]+) days", sentence):
        return "payment", {"paymentDays": 30 if match[1] == "thirty" else int(match[1])}
    if match := re.fullmatch(
        r"(?:ürün kodu|parça kodu|stok kodu) ([a-z]{1,8})[ -]([0-9]{2,10}[a-z0-9/-]*)",
        sentence,
    ):
        return "code", {"code": f"{match[1]}-{match[2]}".upper()}
    if (
        match := re.fullmatch(
            r"(?:ürün kodu|parça kodu|stok kodu) ([a-z0-9][a-z0-9._/+-]{1,79})", sentence
        )
    ) and any(c.isdigit() for c in match[1]):
        return "code", {"code": match[1].upper()}
    if match := re.fullmatch(
        rf"(?:miktar|sipariş miktarı|teklif edilen miktar) (.+) ({UNIT})", sentence
    ):
        return "quantity", {
            "quantity": quantity(match[1]),
            "unit": UNIT_ALIASES.get(match[2], match[2]),
        }
    if sentence in {"stokta var", "stokta yok", "stok yok", "stok mevcut"}:
        return "stock", {
            "stock": "unavailable" if sentence.endswith("yok") else "available"
        }
    if match := re.fullmatch(
        rf"(?:stokta|mevcut stok|stok miktarı) (.+) ({UNIT})(?: (?:var|mevcut))?",
        sentence,
    ):
        count = Decimal(quantity(match[1]).replace(",", "."))
        return "stock", {
            "stock": "available" if count else "unavailable",
            "stockQuantity": count,
            "stockUnit": UNIT_ALIASES.get(match[2], match[2]),
        }
    if match := re.fullmatch(
        r"birim fiyat (.+) (tl|lira|türk lirası) (.+) kuruş", sentence
    ):
        cents = turkish_integer(match[3])
        if not 0 <= cents < 100:
            raise ValueError("ambiguous_price")
        return "price", {
            "unitPrice": f"{turkish_integer(match[1])}.{cents:02d}",
            "currency": "TRY",
        }
    if match := re.fullmatch(
        r"birim fiyat (.+) (" + "|".join(CURRENCIES) + r")", sentence
    ):
        return "price", {
            "unitPrice": quantity(match[1]),
            "currency": CURRENCIES[match[2]],
        }
    if match := re.fullmatch(
        r"teslim(?:at)?(?: süresi)? (.+?) (?:(iş|takvim) )?gün(?:ü)?(?: içinde| içerisinde)?",
        sentence,
    ):
        return "delivery", {
            "deliveryDays": turkish_integer(match[1]),
            "deliveryDayType": {"iş": "business", "takvim": "calendar"}.get(match[2]),
        }
    if match := re.fullmatch(r"teslim(?:at)? tarihi (.+)", sentence):
        return "delivery", {"delivery": spoken_date(match[1])}
    raise ValueError("unsupported_clause")


def interpret(text: str) -> VoiceExtraction:
    groups: dict[str, dict[str, object]] = {}
    conflicting: set[str] = set()
    normal = text.translate(str.maketrans("Iİ", "ıi")).lower().strip()
    for sentence in CLAUSE.split(normal):
        clause = " ".join(sentence.split())
        if not clause or clause in IGNORABLE:
            continue
        try:
            group, current = terms(clause)
            VoiceExtraction.model_validate(
                {**current, "action": "request_human_review"}
            )
        except ValueError:
            return VoiceExtraction(action="request_human_review")
        if group in conflicting:
            continue
        prior = groups.get(group, {})
        if any(prior[key] != current[key] for key in prior.keys() & current.keys()) or (
            group == "delivery" and prior and prior.keys() != current.keys()
        ):
            groups.pop(group)
            conflicting.add(group)
        else:
            groups[group] = {**prior, **current}
    return VoiceExtraction.model_validate(
        {
            **{
                field: value
                for values in groups.values()
                for field, value in values.items()
            },
            "action": "request_human_review",
        }
    )
