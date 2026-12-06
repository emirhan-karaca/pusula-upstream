"""Operator-controlled one-shot process. The web API and ordinary workers never import credentials."""

import argparse
import json
import os
from decimal import Decimal
from pathlib import Path
from time import monotonic
from uuid import UUID

import httpx
import psycopg
from dotenv import dotenv_values
from pydantic import SecretStr

from app.industrial import glimmer, voice, voice_pipeline
from app.industrial.model_io import Source, Usage, post
from app.industrial.voice_terms import EXTRA_FIELDS
from app.industrial.worker import claim

Job = tuple[UUID, UUID, int]


def analyze(
    conn: psycopg.Connection,
    job: Job,
    key: SecretStr,
    transport: httpx.BaseTransport | None = None,
    *,
    voice_transcript: bool = False,
) -> str:
    if not conn.autocommit or not key.get_secret_value():
        raise ValueError("broker_configuration")
    origin = "offline_test" if transport is not None else "live"
    row = conn.execute("SELECT procurement.reserve_model(%s,%s,%s)", job).fetchone()
    if not row or row[0] is None:
        recovered = conn.execute(
            "SELECT procurement.recover_model(%s,%s,%s,%s)", (*job, origin)
        ).fetchone()
        return "failed" if recovered and recovered[0] else "denied"
    started = monotonic()
    dispatched = False
    usage = None
    result: dict = {
        "origin": origin,
        "status": "failed",
        "fields": {},
    }
    try:
        source = Source.model_validate(row[0])
        result["model"] = source.model
        audio = source.operation == "voice"
        if voice_transcript and source.operation != "text":
            raise ValueError("wrong_transcript_source")
        body = (
            voice.request(source)
            if audio
            else voice_pipeline.request(source)
            if voice_transcript
            else glimmer.request(source)
        )
        dispatched = True
        transport_start = monotonic()
        try:
            status, raw = post(source, key, body, transport)
            result["httpStatus"] = status
        finally:
            result["providerMs"] = round((monotonic() - transport_start) * 1000)
        conn.execute("SELECT procurement.audit_model_response(%s,%s)", (job[0], raw))
        if not 200 <= status < 300:
            result["failure"] = "provider_status"
            raise ValueError("provider_status")
        payload = json.loads(raw, object_pairs_hook=glimmer.unique_object)
        if not isinstance(payload, dict):
            raise TypeError("invalid_response")
        usage = (
            voice.usage(payload)
            if audio
            else Usage.model_validate(payload.get("usage"))
        )
        if not audio and payload.get("provider") is not None:
            if payload["provider"] != "Together":
                raise ValueError("unexpected_provider")
            result["provider"] = "Together"
        if audio:
            result["reportedTokens"] = {
                name: payload["usage"].get(name)
                for name in ("input_tokens", "output_tokens")
            }
        if payload.get("model", source.model if audio else None) != source.model:
            raise ValueError("unexpected_model")
        if audio:
            transcript = voice.Transcript.model_validate(payload).text.strip()
            if not transcript:
                raise ValueError("missing_transcript")
            result["transcript"] = transcript
            result["normalizedTranscript"] = voice_pipeline.normalize(transcript)
            result["transcriptStatus"] = "received"
            heard = voice.interpret(transcript)
            observation: glimmer.QuoteObservation = heard
            result["action"] = heard.action
            result["voiceTerms"] = heard.model_dump(
                mode="json", include=set(EXTRA_FIELDS), exclude_none=True
            )
        elif voice_transcript:
            grounded = voice_pipeline.extract(payload, source.bytes().decode("utf8"))
            result.update(
                **grounded,
                validTool=True,
                actionStatus="valid",
                proposedAction="request_human_review",
                commercialExtractionStatus="reported"
                if grounded["citedFields"]
                else "unresolved",
            )
            accepted = {
                key: entry["value"]
                for key, entry in grounded["citedFields"].items()
                if key in glimmer.QuoteObservation.model_fields
            }
            if "paymentDays" in accepted:
                accepted["paymentDays"] = int(accepted["paymentDays"])
            observation = glimmer.QuoteObservation.model_validate(accepted)
        else:
            args = glimmer.tool_arguments(payload)
            result["validTool"] = True
            result.update(validSchema=False, actionStatus="not_evaluated")
            observation = glimmer.validate_observation(args)
            proposal = glimmer.validate_action(args, observation)
            result["actionStatus"] = "valid" if proposal else "rejected"
            if proposal is not None:
                result["proposedAction"] = proposal.action
        result.update(
            validSchema=True,
            status="review",
            fields=observation.model_dump(
                mode="json",
                include=set(glimmer.QuoteObservation.model_fields),
                exclude_none=True,
            ),
            finance=observation.reconciliation(),
            missing=[
                k
                for k in glimmer.QuoteObservation.model_fields
                if getattr(observation, k) is None
            ],
        )
        if audio:
            result["commercialExtractionStatus"] = (
                "reported" if result["fields"] or result["voiceTerms"] else "unresolved"
            )
    except httpx.HTTPError:
        result["failure"] = "transport"
    except (ValueError, TypeError, KeyError, OSError):
        result.setdefault(
            "failure", "invalid_response" if dispatched else "invalid_source"
        )
    if not dispatched:
        usage = Usage(cost=Decimal(0), prompt_tokens=0, completion_tokens=0)
    result["processingMs"] = round((monotonic() - started) * 1000)
    conn.execute(
        "SELECT procurement.settle_model(%s,%s,%s,%s)",
        (
            job[0],
            usage.cost if usage else None,
            usage.prompt_tokens if usage else None,
            usage.completion_tokens if usage else None,
        ),
    )
    recorded = conn.execute(
        "SELECT procurement.publish_model(%s,%s,%s,%s::jsonb)",
        (*job, json.dumps(result)),
    ).fetchone()
    return result["status"] if recorded and recorded[0] else "scope_ended"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--credentials", required=True, type=Path)
    parser.add_argument("--task", required=True, type=UUID)
    args = parser.parse_args()
    key = os.getenv("INDUSTRIAL_OPENROUTER_API_KEY")
    dsn = dotenv_values(args.credentials).get("PROCUREMENT_WORKER_DSN")
    if not key or not dsn:
        return 2
    try:
        with psycopg.connect(dsn, autocommit=True, connect_timeout=5) as conn:
            with conn.transaction() as tx:
                job = claim(conn)
                if job and job[0] != args.task:
                    raise psycopg.Rollback(tx)
            if job and job[0] != args.task:
                return 2
            outcome = analyze(conn, job, SecretStr(key)) if job else "idle"
            print(outcome)
            return int(outcome not in {"idle", "review"})
    except (psycopg.Error, OSError, ValueError):
        print("broker_unavailable")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
