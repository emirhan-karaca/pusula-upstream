import json
import os
from contextlib import ExitStack

import httpx
import pytest
from app.industrial.glimmer import Extraction, extract
from app.industrial.model_broker import analyze
from pydantic import SecretStr, ValidationError
from test_model_budget import setup_call
from test_orchestration import Case, connect


def completion(args):
    return {
        "model": "meta/muse-glimmer-30b",
        "choices": [
            {
                "message": {
                    "tool_calls": [
                        {
                            "type": "function",
                            "function": {
                                "name": "record_supplier_quote",
                                "arguments": json.dumps(args),
                            },
                        }
                    ]
                }
            }
        ],
        "usage": {"cost": "0.001", "prompt_tokens": 310, "completion_tokens": 55},
    }


@pytest.mark.parametrize(
    "args,status",
    [
        (
            {
                "quantity": "2",
                "unitPrice": "1.234,50",
                "unit": "adet",
                "priceUnit": "adet",
                "currency": "TRY",
                "discountPct": "0",
                "vatPct": "20",
                "freight": "0",
                "total": "2962,80",
            },
            "matched",
        ),
        (
            {
                "quantity": "2",
                "unitPrice": "2.00",
                "unit": "kg",
                "priceUnit": "kg",
                "currency": "TRY",
                "discountPct": "0",
                "vatPct": "0",
                "freight": "0",
                "total": "2",
            },
            "conflicting",
        ),
        ({"quantity": "2", "unitPrice": "7"}, "incomplete"),
    ],
)
def test_independent_reconciliation(args, status):
    assert (
        extract(completion({**args, "action": "extract_quote"})).reconciliation()
        == status
    )


def test_arguments_and_tool_are_not_free_text():
    with pytest.raises(ValidationError):
        extract({"choices": [{"message": {"content": "{}"}}]})
    p = completion({"action": "extract_quote"})
    p["choices"][0]["message"]["tool_calls"][0]["function"]["name"] = "send_order"
    with pytest.raises(ValueError, match="unapproved_tool"):
        extract(p)
    with pytest.raises(ValidationError):
        Extraction.model_validate({"action": "extract_quote", "unitPrice": "1.234"})


@pytest.mark.skipif(os.getenv("PUSULA_PG_TESTS") != "1", reason="requires PostgreSQL")
@pytest.mark.parametrize("mode", ["success", "timeout", "invalid"])
def test_broker_image_and_failure(pg, tmp_path, mode):
    with ExitStack() as stack:
        case = Case(pg, stack, tmp_path)
        dsn, job = setup_call(case)
        calls = []

        def reply(req):
            body = json.loads(req.content)
            calls.append(req.url.path)
            user = body["messages"][1]["content"]
            assert (
                len(user) == 1
                and user[0]["type"] == "image_url"
                and user[0]["image_url"]["url"].startswith("data:image/png;base64,")
            )
            if mode == "timeout":
                raise httpx.ReadTimeout("simulated")
            data = completion(
                {"action": "extract_quote", "code": "MK-1042", "unitPrice": "158.77"}
            )
            if mode == "invalid":
                data["choices"] = []
            return httpx.Response(200, json=data)

        with connect(dsn) as conn:
            assert analyze(
                conn, job, SecretStr("fake"), httpx.MockTransport(reply)
            ) == ("review" if mode == "success" else "failed")
            assert (
                analyze(conn, job, SecretStr("fake"), httpx.MockTransport(reply))
                == "denied"
            )
        assert len(calls) == 1
        record = case.owner.execute(
            "SELECT model_analysis FROM industrial.messages WHERE model_analysis IS NOT NULL AND organization_id=%s ORDER BY created_at DESC LIMIT 1",
            (case.org,),
        ).fetchone()[0]
        assert record["origin"] == "offline_test"
        assert bool(record["fields"]) == (mode == "success")
        assert case.owner.execute(
            "SELECT status FROM model_gate.calls WHERE task=%s", (job[0],)
        ).fetchone()[0] == ("unknown" if mode == "timeout" else "settled")
