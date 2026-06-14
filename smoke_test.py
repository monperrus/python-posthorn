from __future__ import annotations

import json
import os
import sys

from python_posthorn import PosthornClient, PosthornValidationError


def main() -> int:
    base_url = os.environ["POSTHORN_BASE_URL"]
    api_key = os.environ["POSTHORN_API_KEY"]
    path = os.environ.get("POSTHORN_PATH")

    client = PosthornClient(base_url, api_key, default_path=path)

    print("healthz:")
    try:
        print(client.healthz())
    except Exception as exc:
        print(f"healthz failed: {exc}", file=sys.stderr)

    if not path:
        print("POSTHORN_PATH not set; skipping send test")
        return 0

    payload = {"message": "smoke test from python-posthorn"}
    try:
        result = client.send(payload, idempotency_key="python-posthorn-smoke-test")
        print("send result:")
        print(json.dumps(result.__dict__, indent=2, sort_keys=True, default=str))
        return 0
    except PosthornValidationError as exc:
        print("validation error:")
        print(json.dumps(exc.validation.fields, indent=2, sort_keys=True))
        return 2
    except Exception as exc:
        print(f"send failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
