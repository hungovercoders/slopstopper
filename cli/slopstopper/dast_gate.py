"""DAST blocking-alerts gate (lifted from .ss/scripts/check-dast-alerts.py).

Decides which ZAP findings should fail the build, with two narrow
exceptions: findings `.zap/rules.tsv` marks IGNORE, and CSP findings on
paths that are explicitly documented in `docs/security/CSP_EXCEPTIONS.md`.

A rules.tsv entry is a plugin id (`10055`, every alert that plugin
raises) or an alert ref (`10055-13`, one alert of it). Some plugins
bundle unrelated alerts under one id: CSP plugin 10055 raises both
"no frame-ancestors fallback" (unfixable with a `<meta>` CSP) and
"style-src unsafe-inline" (a real regression), so a static host can
accept the first and still be gated on the second. ZAP itself only
matches the plugin id, so an alert-ref line is inert to ZAP and decided
here. Each swallowed finding records the entry that swallowed it.

A row with a fourth field, a path glob (`/cdn-cgi/*`), applies on the
matching paths only. That is for a URL the host answers itself, where
the site's own headers can never appear: the alert stays gated on
every page the site does serve. Like alert refs, such rows are the
gate's and never reach ZAP.

Why this filter exists:
The site ships a strict CSP on `/*`. Where a vetted third-party
widget genuinely requires a relaxation (e.g. Giscus on
`/feedback.html`) we admit it via a per-path `[[headers]]` block AND
document it in `CSP_EXCEPTIONS.md`. ZAP correctly flags the relaxed
CSP as a Medium finding. Because that relaxation was reviewed and
approved, this gate swallows that *specific* class of finding on
that *specific* path without quieting any other class of issue.

What still blocks (intentional):
- Any alert with riskcode >= 2 on a path NOT in CSP_EXCEPTIONS.md
- Any non-CSP alert on a documented exception path (XSS, missing
  other headers, CSRF, etc.)
- High (riskcode 3) alerts everywhere, even CSP ones on exception
  paths, because `Refresh policy` and approval still don't make a high-risk
  finding acceptable. Only a `.zap/rules.tsv` IGNORE entry swallows one.

Outputs:
- `.ss/reports/dast/dast-gate.json` with {blocking, swallowed[]}
- The `swallowed_preamble_md()` helper renders the "🛡 Accepted
  findings" block at the top of the report (and so the PR comment),
  naming the entry that swallowed each finding.
"""

from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path
from urllib.parse import urlparse

ZAP_REPORT = Path(".ss/reports/dast/dast-report.json")
EXCEPTIONS_DOC = Path("docs/security/CSP_EXCEPTIONS.md")
ZAP_RULES_FILE = Path(".zap/rules.tsv")
GATE_REPORT = Path(".ss/reports/dast/dast-gate.json")

# ZAP plugin IDs that report on Content Security Policy issues.
# See https://www.zaproxy.org/docs/alerts/ for the full registry.
CSP_PLUGIN_IDS = {"10038", "10055", "10056", "10063"}
CSP_NAME_HINTS = ("content security policy", "csp")

HEADING_RE = re.compile(r"###\s+`?(/[^\s`]+)`?")


# ── Documented-path parser ──────────────────────────────────────────


def documented_exception_paths(doc: Path = EXCEPTIONS_DOC) -> set[str]:
    """Return the set of paths that have an entry under '## Exceptions'."""
    if not doc.exists():
        return set()
    paths: set[str] = set()
    in_section = False
    for raw in doc.read_text().splitlines():
        line = raw.strip()
        if line.startswith("## "):
            in_section = line == "## Exceptions"
            continue
        if in_section and line.startswith("### "):
            m = HEADING_RE.match(line)
            if m:
                paths.add(m.group(1))
    return paths


def rule_scope(line: str) -> str | None:
    """The path glob a rules.tsv row is limited to (its fourth field), or
    None for a row that applies site-wide."""
    parts = line.split("\t")
    if len(parts) >= 4 and parts[3].strip().startswith("/"):
        return parts[3].strip()
    return None


def _ignore_rows(rules_file: Path) -> list[tuple[str, str | None]]:
    """(entry, path glob or None) for each IGNORE row of the rules file."""
    if not rules_file.exists():
        return []
    rows: list[tuple[str, str | None]] = []
    for raw in rules_file.read_text().splitlines():
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        parts = raw.split("\t")
        if len(parts) >= 2 and parts[1].strip().upper() == "IGNORE":
            rows.append((parts[0].strip(), rule_scope(raw)))
    return rows


def scoped_rules(rules_file: Path = ZAP_RULES_FILE) -> dict[str, list[str]]:
    """The IGNORE rows limited to a path: entry → the path globs it is accepted on."""
    scoped: dict[str, list[str]] = {}
    for entry, scope in _ignore_rows(rules_file):
        if scope is not None:
            scoped.setdefault(entry, []).append(scope)
    return scoped


def ignored_rules(rules_file: Path = ZAP_RULES_FILE) -> set[str]:
    """Return the entries (`<pluginid>` or `<pluginid>-<n>` alert refs) marked IGNORE site-wide in .zap/rules.tsv.

    ZAP's `-c` flag stops these rules from FAILing the scan but still
    leaves the findings in the JSON report with their original
    riskcode. The gate honours the same allowlist so a `90003 IGNORE`
    (e.g. SRI on a rotating cross-domain script) doesn't keep
    blocking the build just because ZAP recorded the alert anyway.
    ZAP itself is given the plugin-id rows only (its parser reads the
    first column as an integer); alert refs exist for this gate.
    Rows limited to a path are `scoped_rules`' and are left out here.
    """
    return {entry for entry, scope in _ignore_rows(rules_file) if scope is None}


# ── Alert classification ────────────────────────────────────────────


def ignore_entry(alert: dict, ignored: set[str]) -> str | None:
    """The rules.tsv entry that ignores this alert, or None. The exact
    alert ref (`10055-13`) wins over the plugin id (`10055`)."""
    ref = str(alert.get("alertRef", ""))
    if ref and ref in ignored:
        return ref
    pid = str(alert.get("pluginid", ""))
    return pid if pid in ignored else None


def scoped_entry(alert: dict, path: str, scoped: dict[str, list[str]]) -> str | None:
    """The path-limited rules.tsv row that accepts this alert on `path`,
    as `<entry> on <glob>`, or None."""
    for key in (str(alert.get("alertRef", "")), str(alert.get("pluginid", ""))):
        for pattern in scoped.get(key, ()):
            if path == pattern or fnmatch.fnmatch(path, pattern):
                return f"{key} on {pattern}"
    return None


def is_csp_alert(alert: dict) -> bool:
    pid = str(alert.get("pluginid", ""))
    if pid in CSP_PLUGIN_IDS:
        return True
    name = (alert.get("alert", "") + " " + alert.get("name", "")).lower()
    return any(h in name for h in CSP_NAME_HINTS)


def instance_path(uri: str) -> str:
    return urlparse(uri).path or "/"


def riskcode(alert: dict) -> int:
    try:
        return int(alert.get("riskcode", 0))
    except (TypeError, ValueError):
        return 0


def _match_exception_path(path: str, exception_paths: set[str]) -> str | None:
    """Return the matching exception-path pattern for `path`, or None.

    Documented paths support shell-style globs so site-wide
    relaxations (`/*`) and section-wide relaxations (`/blog/*`) can
    be expressed without listing every actual URL. Literal paths
    still match exactly. Returns the pattern that matched so the
    swallow record carries provenance back to the doc, not the
    resolved URL path. `hygiene:csp-exceptions` holds a `/*` entry to
    the standard of any other, so a site-wide allowance has to document
    what the site-wide policy relaxes.
    """
    for pattern in exception_paths:
        if path == pattern or fnmatch.fnmatch(path, pattern):
            return pattern
    return None


def _classify_instance(alert: dict, uri: str, exception_paths: set[str]) -> dict | None:
    """Return a swallow-record if this instance is a documented CSP exception, else None."""
    if riskcode(alert) >= 3:
        return None  # High-risk CSP findings still block, even on exception paths
    if not is_csp_alert(alert):
        return None
    path = instance_path(uri)
    matched = _match_exception_path(path, exception_paths)
    if matched is None:
        return None
    return {
        "path": matched,
        "uri": uri,
        "pluginid": str(alert.get("pluginid", "")),
        "alertRef": str(alert.get("alertRef", "")),
        "alert": alert.get("alert") or alert.get("name", ""),
        "riskcode": riskcode(alert),
    }


def _rules_record(alert: dict, uri: str, rule: str) -> dict:
    """The swallow-record for a finding a rules.tsv row accepts."""
    return {
        "path": instance_path(uri),
        "uri": uri,
        "pluginid": str(alert.get("pluginid", "")),
        "alertRef": str(alert.get("alertRef", "")),
        "alert": alert.get("alert") or alert.get("name", ""),
        "riskcode": riskcode(alert),
        "source": ".zap/rules.tsv",
        "rule": rule,
    }


def _swallow(
    alert: dict, uri: str, exception_paths: set[str], ignored: set[str], scoped: dict[str, list[str]]
) -> dict | None:
    """The swallow-record for one instance of an alert, or None when it blocks."""
    # A site-wide IGNORE row swallows regardless of path or alert class:
    # the consumer accepted this finding type for the whole site. A row
    # limited to a path swallows it there and nowhere else.
    rule = ignore_entry(alert, ignored) or scoped_entry(alert, instance_path(uri), scoped)
    if rule is not None:
        return _rules_record(alert, uri, rule)
    record = _classify_instance(alert, uri, exception_paths)
    if record is not None:
        record["source"] = "docs/security/CSP_EXCEPTIONS.md"
        record["rule"] = record["path"]
    return record


def classify_alerts(
    zap_data: dict,
    exception_paths: set[str],
    ignored: set[str],
    scoped: dict[str, list[str]] | None = None,
) -> tuple[int, list[dict]]:
    """Return (blocking_count, swallowed_records) across all sites/alerts/instances."""
    blocking = 0
    swallowed: list[dict] = []
    for site in zap_data.get("site", []):
        for alert in site.get("alerts", []):
            if riskcode(alert) < 2:
                continue
            instances = alert.get("instances") or [{"uri": alert.get("url", "")}]
            for inst in instances:
                record = _swallow(alert, inst.get("uri", ""), exception_paths, ignored, scoped or {})
                if record is not None:
                    swallowed.append(record)
                else:
                    blocking += 1
    return blocking, swallowed


def compute_gate(zap_data: dict) -> tuple[int, list[dict]]:
    """Run the full gate using the docs/rules sources on disk."""
    exception_paths = documented_exception_paths()
    return classify_alerts(zap_data, exception_paths, ignored_rules(), scoped_rules())


# ── Reporting ──────────────────────────────────────────────────────


def write_gate_report(blocking: int, swallowed: list[dict]) -> None:
    GATE_REPORT.parent.mkdir(parents=True, exist_ok=True)
    GATE_REPORT.write_text(json.dumps({
        "blocking": blocking,
        "swallowed": swallowed,
    }, indent=2) + "\n")


def _swallowed_by(s: dict) -> str:
    """Which entry swallowed a finding: the rules.tsv line or the documented path."""
    if s.get("source") == ".zap/rules.tsv":
        return f".zap/rules.tsv entry `{s.get('rule') or s['pluginid']}`"
    return f"CSP_EXCEPTIONS.md path `{s.get('rule') or s['path']}`"


def _alert_id(s: dict) -> str:
    return s.get("alertRef") or s["pluginid"]


def swallowed_preamble_md(swallowed: list[dict]) -> str:
    """Render the "🛡 Accepted findings" preamble block, one line per
    swallowed finding naming the entry that swallowed it. Empty string
    when nothing was swallowed, which keeps the report MD clean on the
    happy path.
    """
    if not swallowed:
        return ""
    lines = [
        "### 🛡 Accepted findings (swallowed by gate)",
        "",
        f"{len(swallowed)} finding(s) accepted by `.zap/rules.tsv` or `docs/security/CSP_EXCEPTIONS.md` were filtered out:",
        "",
    ]
    for s in swallowed:
        lines.append(
            f"- **{s['path']}**: alert `{_alert_id(s)}`, "
            f"riskcode {s['riskcode']}, _{s['alert']}_, by {_swallowed_by(s)}"
        )
    lines += [
        "",
        "These do not block the build. They will block again if the entry "
        "is removed or if a higher-risk variant appears.",
        "",
    ]
    return "\n".join(lines) + "\n"


def format_summary_text(blocking: int, swallowed: list[dict]) -> str:
    out = [
        "🕷️  DAST gate",
        f"   blocking alerts (riskcode >= 2): {blocking}",
        f"   swallowed (rules.tsv IGNORE or documented CSP exceptions): {len(swallowed)}",
        "━" * 60,
    ]
    for s in swallowed:
        out.append(
            f"   🛡 {s['path']}: alert={_alert_id(s)} riskcode={s['riskcode']} {s['alert']!r} ← {_swallowed_by(s)}"
        )
    if swallowed:
        out.append("━" * 60)
    if blocking == 0:
        out.append("✅ No blocking findings.")
    else:
        out.append(
            f"❌ {blocking} blocking finding(s). See .ss/reports/dast/dast-report.md."
        )
    return "\n".join(out)
