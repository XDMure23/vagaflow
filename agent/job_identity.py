"""Conservative canonical keys for the same posting reached through tracking URLs."""

from __future__ import annotations

import base64
import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit


def canonical_job_key(url: str) -> str:
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").casefold().removeprefix("www.")
        path = re.sub(r"/+", "/", parts.path).rstrip("/").casefold()
        if not host or not path:
            return ""
        if host.endswith("gupy.io"):
            match = re.search(r"/jobs/(\d+)$", path)
            if match:
                return f"gupy:{match.group(1)}"
            encoded = re.search(r"/job/([^/]+)$", parts.path)
            if encoded:
                try:
                    raw = encoded.group(1)
                    payload = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
                    if str(payload.get("jobId", "")).isdigit():
                        return f"gupy:{payload['jobId']}"
                except (ValueError, KeyError):
                    pass
        if host.endswith("linkedin.com"):
            match = re.search(r"/jobs/view/(\d+)$", path)
            if match:
                return f"linkedin:{match.group(1)}"
        if host in {"boards.greenhouse.io", "job-boards.greenhouse.io"}:
            match = re.search(r"^/([^/]+)/jobs/(\d+)$", path)
            if match:
                return f"greenhouse:{match.group(1)}:{match.group(2)}"
        if host in {"jobs.lever.co", "jobs.eu.lever.co"}:
            match = re.search(r"^/([^/]+)/([a-f0-9-]{16,})(?:/apply)?$", path)
            if match:
                return f"lever:{match.group(1)}:{match.group(2)}"
        if host == "jobs.ashbyhq.com":
            match = re.search(r"^/([^/]+)/([a-f0-9-]{16,})(?:/apply)?$", path)
            if match:
                return f"ashby:{match.group(1)}:{match.group(2)}"
        query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query)
                                 if k.casefold() not in {"source", "jobboardsource", "origem"}
                                 and not k.casefold().startswith("utm_")))
        return f"{host}{path}" + (f"?{query}" if query else "")
    except (TypeError, ValueError):
        return ""
