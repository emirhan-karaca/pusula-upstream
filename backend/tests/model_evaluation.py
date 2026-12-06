"""Offline scoring of saved observations. This module never opens a network connection."""

import argparse
import json
import re
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from app.industrial import glimmer, voice
from app.industrial.glimmer import Extraction

FIXTURES = Path(__file__).parent / "fixtures" / "model_eval"
CRITICAL = {
    "code",
    "quantity",
    "unit",
    "priceUnit",
    "unitPrice",
    "currency",
    "total",
    "delivery",
    "paymentDays",
    "stock",
}
NUMERIC = {
    "quantity",
    "discountPct",
    "vatPct",
    "unitPrice",
    "freight",
    "total",
    "subtotal",
    "paymentDays",
}
FIELDS = set(Extraction.model_fields) - {"action", "missingField"}


def words(text):
    return re.findall(r"[\w-]+", text.casefold().replace("i\u0307", "i"))


def distance(expected, actual):
    costs = list(range(len(actual) + 1))
    for i, x in enumerate(expected, 1):
        nxt = [i]
        for j, y in enumerate(actual, 1):
            nxt.append(min(costs[j] + 1, nxt[-1] + 1, costs[j - 1] + (x != y)))
        costs = nxt
    return costs[-1]


def equal(field, left, right):
    if field in NUMERIC and left is not None and right is not None:
        return Decimal(str(left)) == Decimal(str(right))
    return left == right


def evaluate(truth, observations):
    """Observations are indexed by source SHA; absent fixtures are reported as unevaluated."""
    metrics = defaultdict(lambda: [0, 0])

    def count(key, good, total=1):
        metrics[key][0] += int(good)
        metrics[key][1] += total

    seen = []
    for key in ("agent/unnecessary_handoff", "agent/required_handoff", "agent/missing_completed"):
        count(key, 0, 0)
    for case in truth:
        item = observations.get(case["sha256"])
        if item is None:
            continue
        seen.append(case["file"])
        expected = case["fields"]
        actual = item.get("fields", {})
        if case["modality"] == "image":
            count("glimmer/tool_call", item.get("validTool") is True)
            count("glimmer/schema", item.get("validSchema") is True)
            count(
                "glimmer/finance_classification", item.get("finance") == case["finance"]
            )
            if case["finance"] == "matched":
                count(
                    "glimmer/financial_reconciliation", item.get("finance") == "matched"
                )
            for field in sorted(FIELDS):
                known = expected.get(field) is not None
                correct = equal(field, expected.get(field), actual.get(field))
                count("glimmer/exact/" + field, correct)
                if known and field in CRITICAL:
                    count("glimmer/critical", correct)
                if not known:
                    count("glimmer/unknown_retained", actual.get(field) is None)
                if actual.get(field) is not None:
                    count("glimmer/unsupported", not correct)
            if "followup" in case:
                count(
                    "agent/followup",
                    item.get("action") == "request_missing_information"
                    and item.get("missingField") == case["followup"],
                )
                count(
                    "agent/missing_completed",
                    equal(
                        case["followup"],
                        case.get("followupAnswer"),
                        item.get("followupAnswer"),
                    )
                    if case.get("followupAnswer") is not None
                    else 0,
                    int(case.get("followupAnswer") is not None),
                )
        else:
            ref, got = words(case["transcript"]), words(item.get("transcript", ""))
            count("voice/WER", distance(ref, got), len(ref))
            ref_chars, got_chars = " ".join(ref), " ".join(got)
            count("voice/CER", distance(ref_chars, got_chars), len(ref_chars))
            for key in expected:
                for label, group in [
                    ("number", NUMERIC),
                    ("code", {"code"}),
                    ("terms", {"delivery", "paymentDays"}),
                ]:
                    if key in group:
                        count(
                            "voice/" + label, equal(key, expected[key], actual.get(key))
                        )
        if "status" not in item:
            continue
        if case["review"]:
            count("agent/required_handoff", item.get("status") in {"review", "failed"})
        else:
            count(
                "agent/unnecessary_handoff", item.get("status") in {"review", "failed"}
            )
    return {
        "evaluated": seen,
        "unevaluated": [c["file"] for c in truth if c["file"] not in seen],
        "scores": {
            key: {
                "numerator": good,
                "denominator": n,
                "rate": round(good / n, 6) if n else None,
            }
            for key, (good, n) in sorted(metrics.items())
        },
    }


def replay(truth):
    """Score intentionally imperfect canned provider responses with the application parsers."""
    fixtures = json.loads((FIXTURES / "offline_responses.json").read_text("utf8"))
    observations = {}
    for source in truth:
        payload = fixtures[source["file"]]
        item = {}
        if source["modality"] == "image":
            result = glimmer.extract(payload)
            item.update(
                validTool=True, validSchema=True, finance=result.reconciliation()
            )
        else:
            text = voice.Transcript.model_validate(payload).text
            result = voice.interpret(text)
            item.update(transcript=text)
        item.update(
            action=result.action,
            missingField=result.missingField,
            fields=result.model_dump(
                mode="json", exclude_none=True, exclude={"action", "missingField"}
            ),
        )
        observations[source["sha256"]] = item
    return evaluate(truth, observations)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "observations",
        type=Path,
        nargs="?",
        help="SHA-keyed observations; omit for offline replay",
    )
    args = parser.parse_args()
    reference = json.loads((FIXTURES / "truth.json").read_text("utf8"))
    print(
        json.dumps(
            evaluate(reference, json.loads(args.observations.read_text("utf8")))
            if args.observations
            else replay(reference),
            ensure_ascii=False,
            indent=2,
        )
    )
