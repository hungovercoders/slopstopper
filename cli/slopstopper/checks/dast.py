"""Dynamic Application Security Testing (OWASP ZAP).

Ports the bash security:dast flow:

  task dast:check-tool          (verifies Docker is on PATH)
  + docker run --rm
        -v $PWD/.ss/reports/dast:/zap/wrk/:rw
        ghcr.io/zaproxy/zaproxy:stable
        zap-baseline.py -t <TARGET> -J dast-report.json -I
        [-c zap-rules.tsv]
  + python3 .ss/scripts/generate-dast-md.py
  + python3 .ss/scripts/check-dast-alerts.py

into one self-contained check. Takes a CLI arg (`--target URL`);
plumbed through `slopstopper run security:dast -- --target
https://example.com`.

Two scan modes, picked by whether an OpenAPI spec is configured:

  baseline (default)
      `zap-baseline.py -t <target>` spiders the site from a root URL.
      Right for an HTML surface but useless against a JSON API, which
      has no links to crawl, so it reports next to nothing.

  api (when `api.openapi.spec` or `--spec` is set)
      `zap-api-scan.py -t <spec> -f openapi` reads the spec and
      exercises the operations it declares. `-O` overrides the host in
      the spec so a spec naming production can be scanned against a
      preview URL.

A spec may be a URL or a repo-relative file. A file is staged into the
already-mounted report directory rather than adding a second bind mount
(ZAP only sees `/zap/wrk/`), and removed afterwards. `.zap/rules.tsv` is
staged the same way, reduced to its plugin-id rows: zap-baseline.py reads
column 1 as an integer, so an alert ref such as `10055-5` would crash the
scan. Alert refs are applied by the gate alone, and so are rows limited
to a path by a fourth field (ZAP would apply those everywhere).

Configuration (.slopstopper.yml):

    api:
      openapi:
        spec:            # URL or repo-relative path; unset → baseline mode
        host_override:   # true (default) to pass the target as ZAP's -O

ZAP is Apache-2.0. Subprocess-invokes `docker` to run the official
ZAP image, so the slopstopper-cli wheel ships zero ZAP code.

After ZAP finishes, the in-CLI dast_gate module decides which
findings should block. CSP findings on paths documented in
`docs/security/CSP_EXCEPTIONS.md` (or rule-IDs marked IGNORE in
`.zap/rules.tsv`) are filtered out. See dast_gate's docstring for
the full rules. The swallowed-CSP block is prepended to the report
MD so the PR bot comment keeps showing what got filtered.

Exit codes:
  0: ZAP ran and the gate found no blocking alerts, or API mode was
      requested with no spec configured (graceful skip)
  1: gate found blocking alerts (riskcode >= 2 on a non-swallowed
      finding)
  2: could not run: Docker not installed, nothing listening on
      localhost, the configured spec file does not exist, or ZAP exited
      without a readable report. In that last case the markdown report
      says the scan did not complete and carries ZAP's exit code and
      the last lines it wrote to stderr, so the PR comment shows the
      cause rather than "report not found". No tracking issue opens
      for it: the workflow files one only on exit 1, a verdict.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import time
import urllib.parse
from pathlib import Path

from slopstopper import config, dast_gate, output
from slopstopper.checks import _report, _tools
from slopstopper.checks._contract import scan_incomplete, stderr_tail_md

REPORT_DIR = Path(".ss/reports/dast")
REPORT_JSON = REPORT_DIR / "dast-report.json"
REPORT_MD = REPORT_DIR / "dast-report.md"

DEFAULT_TARGET = "http://localhost:8080"

# Consumed by `slopstopper emit security:dast --target {pr-comment,issue}`.
# Discriminator `DAST Analysis` matches both the pre-flip JS heading
# ("## 🌐 DAST Analysis") and the post-flip report H1 ("# DAST
# Analysis Report") so the same bot comment is reused after the
# workflow flip. Issue title, labels, and follow-up are byte-identical
# to the legacy block.
META = {
    "report_path": str(REPORT_MD),
    "comment_discriminator": "DAST Analysis",
    "issue_title": "⚠️ DAST Security Alerts in Main Branch",
    "issue_labels": ["dast", "security"],
    "issue_followup": "🔔 DAST blocking alerts detected again in commit",
}

RISK_LABELS = {
    "3": "High",
    "2": "Medium",
    "1": "Low",
    "0": "Informational",
}


def _parse_args(args: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="slopstopper run security:dast", add_help=False)
    p.add_argument(
        "url_positional",
        nargs="?",
        default=None,
        help="Site URL to scan (alternative to --target; e.g. http://localhost:8080)",
    )
    p.add_argument("--target", default=DEFAULT_TARGET, help="Site URL to scan (default: http://localhost:8080)")
    p.add_argument(
        "--spec",
        default=None,
        help=(
            "OpenAPI spec (URL or repo-relative file). Switches the scan from "
            "ZAP's site spider to its API scan, which is the only mode that "
            "finds anything on a JSON API"
        ),
    )
    p.add_argument(
        "--no-host-override",
        action="store_true",
        help="Don't pass the target as ZAP's -O host override in API mode",
    )
    p.add_argument("--help", "-h", action="help")
    return p.parse_args(args or [])


def _docker_available() -> bool:
    return shutil.which("docker") is not None


LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")


def _target_is_localhost(target: str) -> bool:
    """Whether the URL's host is this machine. Read from the hostname, so
    `https://example.com/localhost` and `notlocalhost.example` are not."""
    try:
        host = (urllib.parse.urlsplit(target).hostname or "").lower()
    except ValueError:
        return False
    return host in LOCAL_HOSTS or host.endswith(".localhost")


def _localhost_responding(url: str = "http://localhost:8080") -> bool:
    """Whether something is listening on the URL's host and port.

    A TCP connect, not a request: a JSON API whose `/` answers 404 is
    listening, and a request for its root would say otherwise.
    """
    try:
        host = urllib.parse.urlsplit(url).hostname or "localhost"
    except ValueError:
        return False
    try:
        with socket.create_connection((host, int(_target_port(url))), timeout=5):
            return True
    except (OSError, ValueError):
        return False


def _target_port(target: str) -> str:
    """The explicit port in a URL, else 8080: where `slopstopper serve` and the
    bundled server.js listen, and what a portless localhost target has always
    meant here."""
    try:
        port = urllib.parse.urlsplit(target).port
    except ValueError:
        port = None
    return str(port) if port else "8080"


def _with_port(target: str) -> str:
    """The target with its port made explicit, so the probe, the fallback
    server and the Docker rewrite all agree on one."""
    parts = urllib.parse.urlsplit(target)
    try:
        if parts.port:
            return target
    except ValueError:
        return target
    return parts._replace(netloc=f"{parts.netloc}:{_target_port(target)}").geturl()


def _start_local_server(target: str = DEFAULT_TARGET) -> subprocess.Popen | None:
    if not Path("server.js").exists():
        return None
    proc = subprocess.Popen(
        ["node", "server.js"],
        env={**os.environ, "PORT": _target_port(target)},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(30):
        if _localhost_responding(target):
            output.success("Server is ready")
            return proc
        time.sleep(1)
    proc.terminate()
    output.error("Server failed to start within 30 seconds")
    return None


def _docker_host_target(target: str) -> str:
    """Translate a localhost URL to one routable from inside the ZAP container.

    Docker Desktop on macOS routes via the magic host.docker.internal name;
    everywhere else uses the Linux bridge gateway 172.17.0.1. The path and
    query are kept: `http://localhost:8080/api/v1` is scanned at `/api/v1`,
    not at the root.
    """
    if platform.system() == "Darwin":
        host = "host.docker.internal"
    else:
        host = "172.17.0.1"
    parts = urllib.parse.urlsplit(target)
    path = parts.path if parts.path not in ("", "/") else ""
    query = f"?{parts.query}" if parts.query else ""
    return f"http://{host}:{_target_port(target)}{path}{query}"


# ── OpenAPI spec resolution ──────────────────────────────────────


ZAP_RULES_NAME = "zap-rules.tsv"
# How much of ZAP's stderr an incomplete-scan report carries.
STDERR_TAIL_LINES = 20
STAGED_SPEC_NAME = "openapi-spec"


def _resolve_spec(flag_spec: str | None) -> str | None:
    """The configured OpenAPI spec, or None for baseline mode."""
    spec = flag_spec or config.get("api.openapi.spec")
    spec = str(spec).strip() if spec else ""
    return spec or None


def _spec_is_url(spec: str) -> bool:
    return spec.startswith("http://") or spec.startswith("https://")


def _stage_spec_file(spec: str) -> str | None:
    """Copy a local spec into the mounted report dir so ZAP can read it.

    The container only sees `/zap/wrk/`, which is bound to the report
    directory. Staging the spec there keeps the invocation to a single
    bind mount and avoids quoting an arbitrary host path into it.
    Returns the container-side path, or None when the file is missing.
    """
    source = Path(spec)
    if not source.is_file():
        return None
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    staged = REPORT_DIR / f"{STAGED_SPEC_NAME}{source.suffix or '.yaml'}"
    shutil.copyfile(source, staged)
    return f"/zap/wrk/{staged.name}"


def _spec_for_container(spec: str | None) -> str | None:
    """The spec as ZAP can read it from inside its container: a local file
    staged into the mounted report dir, a localhost URL pointed at the
    Docker host, any other URL as it is. None for no spec, or for a file
    that does not exist."""
    if not spec:
        return None
    if not _spec_is_url(spec):
        return _stage_spec_file(spec)
    return _docker_host_target(spec) if _target_is_localhost(spec) else spec


def _cleanup_staged_spec() -> None:
    for path in REPORT_DIR.glob(f"{STAGED_SPEC_NAME}.*"):
        path.unlink(missing_ok=True)


_PLUGIN_ID = re.compile(r"[0-9]+")


def _stage_zap_rules(rules_file: Path = dast_gate.ZAP_RULES_FILE) -> str | None:
    """Stage the plugin-id rows of .zap/rules.tsv for ZAP's `-c`.

    Returns the container-side file name, or None when the file is absent
    or holds no plugin-id row. Alert refs such as `10055-5` and rows limited
    to a path are the gate's: ZAP would apply a path-limited row everywhere.
    """
    if not rules_file.exists():
        return None
    # ZAP reads column 1 with int(), so only ASCII digits may reach it:
    # str.isdigit() also accepts superscripts and other Unicode digits
    # that int() rejects, which would reproduce the crash this prevents.
    rows = [
        line for line in rules_file.read_text().splitlines()
        if _PLUGIN_ID.fullmatch(line.split("\t", 1)[0].strip()) and dast_gate.rule_scope(line) is None
    ]
    if not rows:
        return None
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    (REPORT_DIR / ZAP_RULES_NAME).write_text("\n".join(rows) + "\n")
    return ZAP_RULES_NAME


def _cleanup_zap_rules() -> None:
    (REPORT_DIR / ZAP_RULES_NAME).unlink(missing_ok=True)


def _zap_command(
    target: str,
    *,
    spec: str | None = None,
    host_override: bool = True,
    rules: str | None = None,
) -> list[str]:
    """Build the docker invocation for whichever scan mode applies.

    Split out from `_run_zap` so the command can be asserted in tests,
    because ZAP itself needs a Docker daemon, which CI sandboxes often lack.
    `rules` is the staged rules file name from `_stage_zap_rules`.
    """
    cmd = [
        "docker", "run", "--rm",
        "-v", f"{Path.cwd() / REPORT_DIR}:/zap/wrk/:rw",
        "ghcr.io/zaproxy/zaproxy:stable",
    ]

    if spec:
        cmd += ["zap-api-scan.py", "-t", spec, "-f", "openapi"]
        if host_override and target:
            # The spec's own `servers` block usually names production; -O
            # points the same operations at whatever we're actually scanning.
            cmd += ["-O", target]
    else:
        cmd += ["zap-baseline.py", "-t", target]

    cmd += ["-J", "dast-report.json", "-I"]
    if rules:
        cmd += ["-c", rules]
    return cmd


def _run_zap(
    target: str, *, spec: str | None = None, host_override: bool = True, rules: str | None = None
) -> tuple[int, list[str]]:
    """Run ZAP; return its exit code and the last lines of its stderr.

    The previous run's JSON is removed first: a scan that dies before
    writing must leave no report, not last run's.
    """
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(REPORT_DIR, 0o777)
    REPORT_JSON.unlink(missing_ok=True)
    return _tools.run_tailing_stderr(
        _zap_command(target, spec=spec, host_override=host_override, rules=rules), STDERR_TAIL_LINES
    )


def _incomplete_detail(rc: int, stderr_tail: list[str]) -> str:
    detail = (
        f"ZAP exited {rc} and wrote no readable report (`{REPORT_JSON}`). "
        "The scan is treated as not run, not as clean."
    )
    if not stderr_tail:
        return f"{detail} {stderr_tail_md('ZAP', stderr_tail)}"
    return (
        f"{detail}\n\n{stderr_tail_md('ZAP', stderr_tail)}\n\n"
        "A traceback from `zap-baseline.py` or `zap-api-scan.py` names an input it "
        "could not read (a spec, a rules row); `Unable to find image` or a "
        "connection error is Docker or the network, so re-run."
    )


def _read_data() -> dict:
    """ZAP's JSON report as a dict, or {} when there is no usable report:
    missing, unreadable, undecodable, malformed, or valid JSON that is not
    an object. Every one of those means the scan did not complete, and
    the caller writes the incomplete-scan markdown rather than crashing
    into "Report not found" at the emit step."""
    if not REPORT_JSON.exists():
        return {}
    try:
        data = json.loads(REPORT_JSON.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _collect_alerts(data: dict) -> dict[str, list[dict]]:
    alerts_by_risk: dict[str, list[dict]] = {"3": [], "2": [], "1": [], "0": []}
    for site in data.get("site", []):
        for alert in site.get("alerts", []):
            riskcode = str(alert.get("riskcode", "0"))
            entry = {
                "name": alert.get("name", alert.get("alert", "unknown")),
                "riskcode": riskcode,
                "confidence": alert.get("confidence", "?"),
                "desc": alert.get("desc", "").replace("\n", " ").strip(),
                "instances": len(alert.get("instances", [])),
                "solution": alert.get("solution", "").replace("\n", " ").strip(),
            }
            bucket = alerts_by_risk.get(riskcode, alerts_by_risk["0"])
            bucket.append(entry)
    return alerts_by_risk


def _format_alert_row(alert: dict) -> str:
    name = alert["name"]
    risk = RISK_LABELS.get(alert["riskcode"], "Unknown")
    instances = alert["instances"]
    desc = (alert["desc"][:77] + "...") if len(alert["desc"]) > 80 else alert["desc"]
    return f"| {name} | {risk} | {instances} | {desc} |"


def _format_alert_section(alerts: list[dict], section_title: str, icon: str) -> str:
    if not alerts:
        return ""
    out = f"## {icon} {section_title}\n\n"
    out += "| Alert | Risk | Instances | Description |\n"
    out += "|-------|------|-----------|-------------|\n"
    for alert in alerts:
        out += _format_alert_row(alert) + "\n"
    out += "\n"
    return out


def _build_md_report(data: dict, swallowed: list[dict] | None = None) -> str:
    alerts = _collect_alerts(data)
    high, medium, low, info = alerts["3"], alerts["2"], alerts["1"], alerts["0"]
    total = sum(len(v) for v in alerts.values())

    md = "# DAST Analysis Report\n\n"
    md += f"**Generated**: {_report.generated_at()}\n\n"
    # Pre-emit-flip the workflow's JS prepended this block from
    # dast-gate.json. Now the report owns it directly so the bot
    # comment shows which findings were filtered.
    if swallowed:
        md += dast_gate.swallowed_preamble_md(swallowed) + "\n"
    md += "## Summary\n\n"

    if total == 0:
        md += "## ✅ DAST Status\n\nNo alerts detected.\n\n"
    else:
        md += "| Risk Level | Count |\n"
        md += "|------------|-------|\n"
        md += f"| 🔴 High | {len(high)} |\n"
        md += f"| 🟡 Medium | {len(medium)} |\n"
        md += f"| 🔵 Low | {len(low)} |\n"
        md += f"| ℹ️ Informational | {len(info)} |\n"
        md += f"| **Total** | **{total}** |\n\n"
        md += _format_alert_section(high, "High Risk Alerts", "🔴")
        md += _format_alert_section(medium, "Medium Risk Alerts", "🟡")
        md += _format_alert_section(low, "Low Risk Alerts", "🔵")
        md += _format_alert_section(info, "Informational Alerts", "ℹ️")

    md += "## Guidelines\n\n"
    md += "- **High** and **Medium**: fail the check. Fix them, or record a reviewed false positive in `.zap/rules.tsv`\n"
    md += "- **Low** and **Informational**: reported for review; they don't fail the check\n"
    md += "- Run `task ss:security:dast -- <url>` locally to reproduce\n\n"
    md += "## More Information\n\n"
    md += "- Generated by [OWASP ZAP](https://www.zaproxy.org/)\n"
    md += "- Reports location: `.ss/reports/dast/`\n"
    md += "  - `dast-report.md` (this file)\n"
    md += "  - `dast-report.json` (machine-readable)\n"
    return md


def _prepare_localhost_target(target: str) -> tuple[str | None, subprocess.Popen | None]:
    """For a localhost target, ensure a server is running and rewrite the URL
    to be reachable from inside the ZAP container.

    The probe, the `server.js` fallback and the rewrite all use the target's
    port (8080 when the URL names none), so a server on any port counts and
    the fallback listens where ZAP will look. Returns (rewritten_target,
    owned_server_proc). If a server we don't own was already listening,
    owned_server_proc is None. If we can't bring a server up, returns
    (None, None).
    """
    target = _with_port(target)
    server_proc: subprocess.Popen | None = None
    if not _localhost_responding(target):
        server_proc = _start_local_server(target)
        if server_proc is None:
            return None, None
    rewritten = _docker_host_target(target)
    output.status("📍", f"Using Docker-compatible target: {rewritten}")
    return rewritten, server_proc


def _print_summary(data: dict) -> None:
    alerts = _collect_alerts(data)
    blocking = len(alerts["3"]) + len(alerts["2"])
    total = sum(len(v) for v in alerts.values())
    if blocking > 0:
        output.warn(f"Found {blocking} high/medium alert(s) (total {total})")
    elif total > 0:
        output.info(f"Found {total} alert(s), but none are high/medium")
    else:
        output.success("No alerts detected")
    output.footer(REPORT_DIR, [REPORT_MD.name])


def _run_gate(data: dict) -> int:
    """Apply the CSP-exception gate and write its outputs.

    Returns 0 if no blocking alerts remain, 1 otherwise.
    """
    blocking, swallowed = dast_gate.compute_gate(data)
    dast_gate.write_gate_report(blocking, swallowed)
    # Re-render the report with the swallowed-CSP preamble so the
    # bot comment surfaces what got filtered.
    REPORT_MD.write_text(_build_md_report(data, swallowed=swallowed))
    output.blank()
    output._emit(dast_gate.format_summary_text(blocking, swallowed))
    return 0 if blocking == 0 else 1


def run(args: list[str] | None = None) -> int:
    if not _docker_available():
        output.error("Docker is required to run OWASP ZAP")
        output._emit("Please install Docker: https://docs.docker.com/get-docker/")
        return 2

    parsed = _parse_args(args)
    target = parsed.url_positional or parsed.target
    spec = _resolve_spec(parsed.spec)

    scan_spec = _spec_for_container(spec)
    if spec and scan_spec is None:
        output.error(f"OpenAPI spec not found: {spec}")
        output._emit("   Set api.openapi.spec to a file in the repo, or to a URL.")
        return 2

    mode = "API scan (OpenAPI)" if spec else "baseline scan"
    output.status("🌐", f"Running DAST {mode} against {target}…")
    if spec:
        output._emit(f"   Spec: {spec}")

    server_proc: subprocess.Popen | None = None
    try:
        if _target_is_localhost(target):
            target, server_proc = _prepare_localhost_target(target)
            if target is None:
                output.error("Nothing listening on localhost and no server.js to start.")
                output._emit("   Start your app's server first, then re-run.")
                return 2

        host_override = not parsed.no_host_override and config.get_bool(
            "api.openapi.host_override", True
        )
        rc, stderr_tail = _run_zap(
            target, spec=scan_spec, host_override=host_override, rules=_stage_zap_rules()
        )
        data = _read_data()
        if not data:
            return scan_incomplete(
                REPORT_DIR, REPORT_MD, "DAST Analysis Report", _incomplete_detail(rc, stderr_tail)
            )
        REPORT_MD.write_text(_build_md_report(data))
        _print_summary(data)
        return _run_gate(data)
    finally:
        if server_proc is not None:
            server_proc.terminate()
        _cleanup_staged_spec()
        _cleanup_zap_rules()
