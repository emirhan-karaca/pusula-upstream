"""One bounded live poll for cron, a service timer or manual operation."""

import argparse
import os
from urllib.parse import urlsplit

import httpx

API = "/api/v2/industrial"


def run(origin: str, username: str, password: str, *, mail: bool, erp: bool, max_mail: int) -> dict:
    parsed = urlsplit(origin)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
        or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise ValueError("HTTPS origin required")
    base = origin.rstrip("/")
    with httpx.Client(base_url=base, timeout=75, headers={"Origin": base},
                      follow_redirects=False, trust_env=False) as client:
        client.post(API + "/session", json={"username": username, "password": password}).raise_for_status()
        try:
            result = {}
            if mail:
                sent = received = 0
                for _ in range(max_mail):
                    response = client.post(API + "/mail/poll")
                    response.raise_for_status()
                    payload = response.json()
                    received += payload["received"]
                    if payload["delivery"] != "sent":
                        break
                    sent += 1
                result["mail"] = {"smtp_accepted": sent, "matched_replies": received}
            if erp:
                preview = client.post(API + "/data/erp/preview")
                preview.raise_for_status()
                stage = preview.json()
                plan = stage["plan_id"]
                from uuid import UUID
                client.post(API + "/data/plans/" + str(UUID(plan)) + "/commit").raise_for_status()
                result["erp"] = {"committed": True, "changes": sum(stage["counts"].values())}
            return result
        finally:
            client.post(API + "/session/end")


def main() -> int:
    args = argparse.ArgumentParser()
    args.add_argument("--mail", action="store_true")
    args.add_argument("--erp", action="store_true")
    args.add_argument("--max-mail", type=int, default=4)
    options = args.parse_args()
    if not (options.mail or options.erp) or not 1 <= options.max_mail <= 4:
        args.error("Select a scheduled operation and a mail limit between 1 and 4.")
    try:
        result = run(
            os.environ["PUSULA_RUNNER_ORIGIN"], os.environ["PUSULA_RUNNER_LOGIN"],
            os.environ["PUSULA_RUNNER_PASSWORD"],
            mail=options.mail, erp=options.erp, max_mail=options.max_mail,
        )
    except (KeyError, ValueError, httpx.HTTPError):
        print("Pilot eşitleme başarısız oldu. Erişimi ve son aktarım durumunu kontrol edin.")
        return 1
    print(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
