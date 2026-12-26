"""Calls from a machine of the user's own (mail triage, routines) to the Compass server."""

import json
import urllib.request

from app.config import get_settings


def api(token: str, method: str, path: str, body: dict | None = None):
    request = urllib.request.Request(
        get_settings().compass_url.rstrip("/") + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.loads(response.read())
