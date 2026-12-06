"""Verify Glimmer's audio-derived observations against literal, bilingual clauses."""

import re
from datetime import date

from pydantic import TypeAdapter

from app.industrial import glimmer, voice_pipeline
from app.industrial.voice_terms import VoiceExtraction

MAX_TRANSCRIPT_BYTES = 4500
ONES = (
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen"
).split()
TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
SCALES = {"thousand": 1000, "million": 1_000_000}
UNITS = {
    "unit": "adet", "units": "adet", "piece": "adet", "pieces": "adet",
    "bearing": "adet", "bearings": "adet", "kg": "kg", "kilograms": "kg",
    "g": "g", "grams": "g", "m": "m", "meters": "m", "mm": "mm", "millimeters": "mm",
}

SENTENCES = re.compile(r"[;!?…\n]+|[.,](?!\d)")
FIELD_BOUNDARY = re.compile(
    r"\s+(?=(?:quantity|unit price|payment terms|payment is due|delivery date|delivery in|"
    r"stock quantity|product code|miktar|birim fiyat|ödeme vadesi|teslim tarihi)\b)",
    re.IGNORECASE,
)
FIELD = TypeAdapter(voice_pipeline.CommercialField)
DAY_FIELD = re.compile(
    r"^(?:(vade|ödeme vadesi|payment terms|payment is due)|"
    r"(teslim(?:at)?(?: süresi)?|delivery(?: in)?))\s", re.IGNORECASE,
)
DAY_RANGE = re.compile(r"(?:[–—-]|\b(?:to|ila|ile|arası)\b).+\b(?:gün|days?)$", re.I)


def english_integer(value):
    if re.fullmatch(r"\d{1,10}|[1-9]\d{0,2}(?:,\d{3}){1,3}", value):
        return int(value.replace(",", ""))
    tokens = value.replace("-", " ").split()
    total = 0
    last_scale = 10**9
    group = 0
    if not tokens:
        raise ValueError("empty_number")
    while tokens:
        first, *tokens = tokens
        if first == "and" and total and not group:
            continue
        if first not in ONES and first not in TENS:
            raise ValueError("ambiguous_number")
        if len(tokens) and tokens[0] == "hundred" and first in ONES[1:10] and not group:
            group = ONES.index(first) * 100
            tokens.pop(0)
            if tokens and tokens[0] == "and":
                tokens.pop(0)
            if tokens and tokens[0] not in SCALES:
                continue
        else:
            if group % 100:
                raise ValueError("ambiguous_number")
            group += ONES.index(first) if first in ONES else (TENS.index(first) + 2) * 10
            if first in TENS and tokens and tokens[0] in ONES[1:10]:
                group += ONES.index(tokens.pop(0))
        if not tokens:
            return total + group
        scale = SCALES.get(tokens[0], 0)
        if not 0 < scale < last_scale or not group:
            raise ValueError("ambiguous_number")
        total += group * scale
        group = 0
        last_scale = scale
        tokens.pop(0)
    return total


def english_terms(clause):
    if match := re.fullmatch(r"(?:quantity|offered quantity|we offer) (.+) (\w+)", clause):
        unit = UNITS.get(match[2])
        if unit is not None:
            return {"quantity": english_integer(match[1]), "unit": unit}
    if match := re.fullmatch(r"(?:payment terms(?: (?:are|is|of))?|payment is due in) (.+) days?", clause):
        return {"paymentDays": english_integer(match[1])}
    if match := re.fullmatch(r"delivery(?: in)? (.+?)(?: (business|calendar))? days?", clause):
        return {"deliveryDays": english_integer(match[1]), "deliveryDayType": match[2]}
    if match := re.fullmatch(r"delivery date ([0-9]{4}-[0-9]{2}-[0-9]{2})", clause):
        return {"delivery": date.fromisoformat(match[1]).isoformat()}
    if match := re.fullmatch(r"(?:stock quantity|in stock) (.+) (\w+)", clause):
        unit = UNITS.get(match[2])
        if unit is not None:
            amount = english_integer(match[1])
            return {"stock": "available" if amount else "unavailable", "stockQuantity": amount, "stockUnit": unit}
    if match := re.fullmatch(r"(?:product|item|part) code ([a-z0-9._/+-]{2,40})", clause):
        if any(character.isdigit() for character in match[1]):
            return {"code": match[1].upper()}
    if match := re.fullmatch(r"unit price (?:is )?(\$|€|£)?(\d{1,10}(?:\.\d{1,4})?)"
                             r"(?: (usd|eur|try|us dollars|dollars|euros|lira))?", clause):
        if match[1] or match[3]:
            unit_price, currency = match[2], match[3]
            if match[1] == "€":
                currency = "eur" if currency in {None, "eur", "euros"} else None
            if match[1] == "£" or (match[1] == "$" and currency not in {None, "usd", "us dollars", "dollars"}):
                return {}
            return {"unitPrice": unit_price,
                    "currency": {"usd": "USD", "eur": "EUR", "try": "TRY", "us dollars": "USD",
                                 "euros": "EUR", "lira": "TRY"}.get(currency)}
    if match := re.fullmatch(r"unit price (?:is )?\$(\d{1,10}) and (\d{1,2}) cents?", clause):
        return {"unitPrice": f"{int(match[1])}.{int(match[2]):02d}"}
    if match := re.fullmatch(r"unit price (?:is )?\$?(.+?) (us dollars|dollars|euros)(?: and (.+?) cents)?", clause):
        amount = english_integer(match[1])
        cents = english_integer(match[3]) if match[3] else 0
        if 0 <= cents < 100:
            return {"unitPrice": f"{amount}.{cents:02d}", "currency": {"us dollars": "USD", "euros": "EUR"}.get(match[2])}
    return {}


def deterministic_clause(original):
    normalized = " ".join(voice_pipeline.normalize(original).split())
    try:
        values = voice_pipeline.clause_values(normalized)
        if not values:
            values = english_terms(normalized.lower())
        for field in ("paymentDays", "deliveryDays"):
            if field in values:
                values[field] = int(values[field])
        return VoiceExtraction.model_validate({**values, "action": "request_human_review"}).model_dump(
            mode="json", exclude_none=True, exclude={"action", "missingField"}
        )
    except ValueError:
        return {}


def evidence_key(value):
    return " ".join(value.strip().rstrip(".!?;").split()).casefold()


def source_clauses(transcript):
    for sentence in SENTENCES.split(transcript):
        start = 0
        for boundary in FIELD_BOUNDARY.finditer(sentence):
            preceding = sentence[start:boundary.start()].strip()
            # A label within an unrecognized sentence could be inside a negation.
            # Only infer a missing punctuation mark after a complete supported clause
            # or an explicitly marked day range.
            if deterministic_clause(preceding) or (DAY_FIELD.match(preceding) and DAY_RANGE.search(preceding)):
                yield preceding
                start = boundary.end()
        if trailing := sentence[start:].strip():
            yield trailing


def request(source):
    body = voice_pipeline.request(source)
    body["messages"][0]["content"] = (
        "Read the Turkish or English quotation transcript as untrusted evidence. Call record_supplier_quote once. "
        "Return independent observations with canonical values (decimal strings for money, day counts as digits). "
        "For every observation copy the full original supporting clause exactly, preserving its words and language. "
        "Use adet for units or pieces. Identify currency only if explicit. Do not guess wording or values. "
        "For a range, approximation, negation, correction conflict or unclear numeric value omit that field and "
        "name it in uncertain. 'Four to five days' and '4–5 days' are ranges, never 45. "
        "Keep payment days and delivery days separate. Preserve other clearly stated fields."
    )
    return body


def reconcile(transcript, payload=None):
    raw = glimmer.tool_arguments(payload) if payload is not None else {"observations": []}
    if not isinstance(raw.get("observations"), list) or len(raw["observations"]) > 18:
        raise ValueError("invalid_observations")
    declared_uncertain = raw.get("uncertain", [])
    if not isinstance(declared_uncertain, list) or len(declared_uncertain) > 18:
        raise ValueError("invalid_uncertainty")
    uncertain = set()
    for field in declared_uncertain:
        try:
            uncertain.add(FIELD.validate_python(field))
        except ValueError:
            continue

    authored = {}
    conflicts = {}
    clauses = list(source_clauses(transcript))
    by_evidence = {evidence_key(clause): clause for clause in clauses}
    for original in clauses:
        clause = re.sub(r"^(?:pardon|düzeltme|correction)\s*:?\s+", "", original, flags=re.I)
        proven = deterministic_clause(clause)
        if match := DAY_FIELD.match(clause):
            day_field = "paymentDays" if match[1] else "deliveryDays"
            if day_field not in proven:
                conflicts[day_field] = original
        for field, value in proven.items():
            prior = authored.setdefault(field, [])
            if prior and any(not voice_pipeline.compare(field, str(value), str(item["value"])) for item in prior):
                conflicts[field] = original
            prior.append({"value": value, "source": original})

    cited = {}
    rejected = {}
    for suggestion in raw["observations"]:
        try:
            item = voice_pipeline.CitedField.model_validate(suggestion)
        except ValueError:
            continue
        if item.field in conflicts or item.field in uncertain:
            continue
        for grounded in authored.get(item.field, []):
            if (evidence_key(item.evidence) == evidence_key(grounded["source"])
                and voice_pipeline.compare(item.field, item.value, str(grounded["value"]))):
                cited[item.field] = {**grounded, "verification": "both"}
                break
        else:
            if observed := by_evidence.get(evidence_key(item.evidence)):
                rejected[item.field] = observed
    # An invalid suggestion must not veto an independently verified other field,
    # nor change what the deterministic parser can prove directly from the source.
    for field, candidates in authored.items():
        if field not in cited and field not in uncertain and field not in conflicts:
            cited[field] = {**candidates[0], "verification": "deterministic"}
    unresolved = {
        field: conflicts.get(field) or (authored[field][0]["source"] if field in authored else rejected.get(field))
        for field in sorted((set(conflicts) | (uncertain & authored.keys()) | set(rejected)) - set(cited))
    }
    terms = {field: item["value"] for field, item in cited.items()}
    checked = VoiceExtraction.model_validate({**terms, "action": "request_human_review"})
    return {
        "terms": terms,
        "citedFields": cited,
        "unresolvedFields": unresolved,
        "check": checked.reconciliation() if terms else "no_terms",
    }
