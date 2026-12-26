"""JSON header-source adapter.

Parses `[{"for": "/path", "values": {"Header-Name": "value"}}, ...]`,
the format slopstopper.dev uses in worker/headers.json. A Cloudflare
Worker reads the same file and applies headers per request.

Anything else raises `ValueError`. Another tool's shape (a `vercel.json`
object, say) used to parse as "no rules", so the drift check passed a file
it had not read.
"""

from __future__ import annotations

import json
from pathlib import Path

from slopstopper.headers_adapters.csp import CSP_HEADER, find_header


def parse(path: Path) -> list[dict]:
    """Return [{for: str, csp: str | None}, ...] for each entry in the JSON array."""
    raw = json.loads(path.read_text())
    if not isinstance(raw, list):
        raise ValueError(
            f"{path} holds a JSON {type(raw).__name__}, not the array of "
            '{"for": "/path", "values": {...}} entries this adapter reads'
        )
    rules: list[dict] = []
    for index, entry in enumerate(raw):
        for_path = entry.get("for") if isinstance(entry, dict) else None
        values = (entry.get("values") or {}) if isinstance(entry, dict) else None
        if not isinstance(for_path, str) or not isinstance(values, dict):
            raise ValueError(
                f"{path}: entry {index} is not "
                '{"for": "/path", "values": {"Header-Name": "value"}}'
            )
        csp = find_header(values, CSP_HEADER)
        rules.append({"for": for_path, "csp": csp if isinstance(csp, str) else None})
    return rules
