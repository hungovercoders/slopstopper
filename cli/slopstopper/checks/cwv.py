"""Core Web Vitals audit (Lighthouse CI wrapper).

Implements the reliability:cwv flow:

  slopstopper run reliability:cwv -- --url https://your-site.example.com

  which is, under the covers:

  npx lhci autorun --collect.url="$CWV_URL" --config=<resolved lhci config>

Subprocess-invokes `npx lhci`. Lighthouse CI is Apache-2.0, and the
slopstopper-cli wheel ships zero Lighthouse code.

After lhci finishes, cwv.py reads the latest `.lighthouseci/lhr-*.json`,
extracts the four headline metrics (Performance, LCP, TBT, CLS) plus
FCP, and writes `.ss/reports/cwv/cwv-report.md` with the threshold
table. emit.py then builds the PR comment or issue from that report,
the same way it does for every other check.

Configuration: thresholds and the lhci config path live in the
`.ss/lighthouserc.json` override (or the package-data fallback under
`cli/slopstopper/data/lighthouserc.json`). The dev config skips the
`is-crawlable` audit: previews (workers.dev, Vercel, Netlify) answer
`X-Robots-Tag: noindex` by design, which would sink SEO to ~0.6. The
prod config keeps it, because noindex in production is a real bug. cwv.py's threshold-table
limits mirror that file so the rendered table matches what lhci
actually enforced.

  reliability:
    cwv:
      public_report: false   # true uploads the full Lighthouse report
                             # (screenshots, page content) to Google's
                             # temporary public storage and links it

The upload target is set on the lhci command line, so it overrides
whatever an ejected `.ss/lighthouserc.json` says. By default the HTML
reports stay local under `.ss/reports/cwv/lighthouse/`.

Exit codes:
  0: lhci passed all thresholds
  1: lhci audited the page and failed a threshold (report still written)
  2: npx (Node.js) not available, the URL is missing, the Lighthouse
      config does not exist, or lhci didn't run to a verdict: any exit
      other than 0/1, or an exit 1 with no Lighthouse result written this
      run (Chrome failed to launch, collection aborted)
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from slopstopper import config, output, templates
from slopstopper.checks import _tools
from slopstopper.checks._contract import runner_exit

REPORT_DIR = Path(".ss/reports/cwv")
REPORT_MD = REPORT_DIR / "cwv-report.md"
LHCI_DIR = Path(".lighthouseci")
HTML_DIR = REPORT_DIR / "lighthouse"

# The bundled config's limits, as (label, limit as text, limit, direction).
# The report's table uses the limits of the config the run resolved (see
# `_thresholds`); these stand in when that config cannot be read.
THRESHOLDS = {
    "performance": ("Performance score", "≥ 70", 70, "min"),
    "lcp":         ("LCP", "≤ 4 s",    4000, "max"),
    "tbt":         ("TBT", "≤ 600 ms",  600, "max"),
    "cls":         ("CLS", "≤ 0.25",  0.25, "max"),
}
# Where each row's limit lives in a lighthouserc `assertions` block.
_ASSERTION_KEYS = {
    "performance": ("categories:performance", "minScore"),
    "lcp": ("largest-contentful-paint", "maxNumericValue"),
    "tbt": ("total-blocking-time", "maxNumericValue"),
    "cls": ("cumulative-layout-shift", "maxNumericValue"),
}
ASSERTION_RESULTS = LHCI_DIR / "assertion-results.json"

# Consumed by `slopstopper emit reliability:cwv --target pr-comment|issue`.
# Discriminator `🚦 Core Web Vitals` matches the pre-flip github-script
# block's PR comment heading so the same bot comment is reused after
# the workflow flip.
META = {
    "report_path": str(REPORT_MD),
    "comment_discriminator": "🚦 Core Web Vitals",
    "issue_title": "❌ Core Web Vitals Below Threshold",
    "issue_labels": ["cwv-failure", "reliability"],
    "issue_followup": "🔔 Core Web Vitals failure recurred in commit",
    "issue_close_comment": "✅ Core Web Vitals are now passing all thresholds. Closing automatically.",
}


def _parse_args(args: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="slopstopper run reliability:cwv", add_help=False)
    p.add_argument(
        "url_positional",
        nargs="?",
        default=None,
        help="Site URL to audit (alternative to --url; e.g. http://localhost:8080)",
    )
    p.add_argument("--url", default=None, help="Site URL to audit (else $CWV_URL)")
    p.add_argument(
        "--prod",
        action="store_true",
        help="Use the stricter prod lighthouserc (default: dev). "
        "Workflows pass this on deployment_status / schedule events.",
    )
    p.add_argument(
        "--config",
        default=None,
        help="Explicit Lighthouse CI config path. Overrides --prod resolution. "
        "Default resolution: .ss/lighthouserc[.prod].json override, else package data.",
    )
    p.add_argument("--help", "-h", action="help")
    return p.parse_args(args or [])


_npx_available = _tools.npx_available


def _resolve_url(parsed_url: str | None) -> str | None:
    return parsed_url or os.environ.get("CWV_URL")


def _build_cmd(url: str, config_path: str, public_report: bool = False) -> list[str]:
    upload = (
        ["--upload.target=temporary-public-storage"]
        if public_report
        else ["--upload.target=filesystem", f"--upload.outputDir={HTML_DIR}"]
    )
    return [
        "npx", "lhci", "autorun",
        f"--collect.url={url}",
        f"--config={config_path}",
        *upload,
    ]


def _run_lhci(cmd: list[str]) -> tuple[int, str]:
    """Run lhci, tee its output to our stdout, and return (exit_code, captured_output)."""
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1
    )
    chunks: list[str] = []
    assert proc.stdout is not None
    for line in proc.stdout:
        sys.stdout.write(line)
        sys.stdout.flush()
        chunks.append(line)
    rc = proc.wait()
    return rc, "".join(chunks)


# ── lhci JSON parsing + report rendering ─────────────────────────


def _lhr_paths() -> list[Path]:
    return sorted(LHCI_DIR.glob("lhr-*.json")) if LHCI_DIR.exists() else []


def _latest_lhr_json() -> Path | None:
    reports = _lhr_paths()
    return reports[-1] if reports else None


def _limit_text(metric: str, limit: float) -> str:
    if metric == "performance":
        return f"≥ {limit:g}"
    if metric == "lcp":
        return f"≤ {limit / 1000:g} s"
    if metric == "tbt":
        return f"≤ {limit:g} ms"
    return f"≤ {limit:g}"


def _configured_limit(assertions: dict, metric: str) -> float | None:
    """The limit a lighthouserc `assertions` block sets for a table row, or
    None when it asserts nothing there (absent, or switched `off`)."""
    key, option = _ASSERTION_KEYS[metric]
    rule = assertions.get(key)
    if not isinstance(rule, list) or len(rule) < 2 or rule[0] == "off" or not isinstance(rule[1], dict):
        return None
    limit = rule[1].get(option)
    if not isinstance(limit, (int, float)) or isinstance(limit, bool):
        return None
    return limit * 100 if metric == "performance" else limit


def _thresholds(config_path: Path | None) -> dict:
    """The table's limits, read from the config lhci ran with, so an
    ejected `.ss/lighthouserc.json` with its own budgets is reported
    against those. A row the config does not assert has no limit. A
    config that is not readable JSON leaves the bundled limits."""
    if config_path is None:
        return THRESHOLDS
    try:
        assertions = json.loads(config_path.read_text())["ci"]["assert"]["assertions"]
    except (OSError, ValueError, KeyError, TypeError):
        return THRESHOLDS
    if not isinstance(assertions, dict):
        return THRESHOLDS
    table = {}
    for metric, (label, _text, _limit, direction) in THRESHOLDS.items():
        limit = _configured_limit(assertions, metric)
        table[metric] = (label, _limit_text(metric, limit) if limit is not None else "not asserted", limit, direction)
    return table


def _assertion_failures() -> list[dict]:
    """What lhci's assertions found wrong in this run, from the file it
    writes beside the results. The table covers four metrics; the config
    asserts more (`categories:seo`, anything an ejected config adds), and
    a run can fail on those alone."""
    try:
        results = json.loads(ASSERTION_RESULTS.read_text())
    except (OSError, ValueError):
        return []
    if not isinstance(results, list):
        return []
    return [r for r in results if isinstance(r, dict) and not r.get("passed", False)]


def _failure_rows(failures: list[dict]) -> list[str]:
    rows = []
    for failure in failures:
        audit = str(failure.get("auditId", "?"))
        if failure.get("auditProperty"):
            audit += f".{failure['auditProperty']}"
        level = "" if failure.get("level", "error") == "error" else " (warning, does not fail the check)"
        expected = f"{failure.get('operator', '')} {failure.get('expected', '?')}".strip()
        rows.append(f"| `{audit}` {failure.get('name', '')}{level} | {expected} | {failure.get('actual', '?')} |")
    return rows


def _best_of(runs: list[dict[str, float | None]]) -> dict[str, float | None]:
    """One value per metric across the runs: the best, which is what lhci's
    default (optimistic) aggregation asserts on. The last run alone can
    show a miss the check did not fail on."""
    best: dict[str, float | None] = {}
    for metric in ("performance", "lcp", "tbt", "cls", "fcp"):
        values = [run[metric] for run in runs if run.get(metric) is not None]
        if not values:
            best[metric] = None
        else:
            best[metric] = max(values) if metric == "performance" else min(values)
    return best


def _extract_metrics(lhr: dict) -> dict[str, float | None]:
    """Pull the four headline metrics + FCP from a Lighthouse result JSON."""
    categories = lhr.get("categories") or {}
    audits = lhr.get("audits") or {}
    perf_cat = categories.get("performance") or {}

    def _audit_value(key: str) -> float | None:
        audit = audits.get(key) or {}
        value = audit.get("numericValue")
        return float(value) if isinstance(value, (int, float)) else None

    perf_score = perf_cat.get("score")
    return {
        "performance": round(perf_score * 100) if isinstance(perf_score, (int, float)) else None,
        "lcp": _audit_value("largest-contentful-paint"),
        "tbt": _audit_value("total-blocking-time"),
        "cls": _audit_value("cumulative-layout-shift"),
        "fcp": _audit_value("first-contentful-paint"),
    }


def _format_value(metric: str, value: float | None) -> str:
    if value is None:
        return "N/A"
    if metric == "performance":
        return f"{int(value)}/100"
    if metric == "cls":
        return f"{value:.3f}"
    return f"{int(round(value))} ms"


def _passes(metric: str, value: float | None, thresholds: dict | None = None) -> bool | None:
    """Whether the value is within the limit; None when there is no value."""
    if value is None:
        return None
    _, _, threshold, direction = (thresholds or THRESHOLDS)[metric]
    return value >= threshold if direction == "min" else value <= threshold


def _metric_cell(metric: str, value: float | None, thresholds: dict) -> str:
    if thresholds[metric][2] is None:
        return _format_value(metric, value)
    return f"{_icon(_passes(metric, value, thresholds))} {_format_value(metric, value)}"


def _icon(passed: bool | None) -> str:
    if passed is None:
        return "⚠️"
    return "✅" if passed else "❌"


def _extract_report_url(output: str) -> str | None:
    """lhci prints the storage URL to stdout. Capture the first one."""
    match = re.search(r"https://storage\.googleapis\.com/\S+", output)
    return match.group(0) if match else None


def _build_report_md(
    url: str,
    metrics: dict[str, float | None],
    report_url: str | None,
    overall_pass: bool,
    thresholds: dict | None = None,
    failures: list[dict] | None = None,
) -> str:
    thresholds = thresholds or THRESHOLDS
    status = "✅ PASSED" if overall_pass else "❌ FAILED"
    lines: list[str] = [
        f"## 🚦 Core Web Vitals {status}",
        "",
        f"**URL audited:** {url}",
        "",
        "| Metric | Threshold | Status |",
        "|--------|-----------|--------|",
    ]
    for key, (label, threshold_str, _, _) in thresholds.items():
        lines.append(f"| {label} | {threshold_str} | {_metric_cell(key, metrics.get(key), thresholds)} |")
    lines.append("")
    if failures:
        lines += ["### What the assertions found", "", "| Assertion | Expected | Actual |", "|---|---|---|"]
        lines += _failure_rows(failures)
        lines.append("")
    if report_url:
        lines.append(f"[📊 Full Lighthouse Report]({report_url})")
    else:
        lines.append(
            f"📊 Full Lighthouse HTML reports: `{HTML_DIR}/` "
            "(in CI, the `lighthouse-reports` workflow artifact)."
        )
    lines.append("")
    lines.append("### How to run locally")
    lines.append("")
    lines.append("```bash")
    lines.append("slopstopper run reliability:cwv -- --url https://your-site.example.com")
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def _write_report(url: str, output: str, lhci_exit: int, config_path: Path | None = None) -> None:
    """Write the markdown report from this run's Lighthouse results, lhci's
    assertion results and its stdout. `lhci_exit` is the check's exit
    code: 0 passed, 1 failed an assertion, anything else did not run."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if lhci_exit not in (0, 1):
        REPORT_MD.write_text(
            "## 🚦 Core Web Vitals ⚠️ DID NOT RUN\n\n"
            f"**URL audited:** {url}\n\n"
            "Lighthouse CI did not get as far as auditing the page (no browser, a config error, "
            "or the URL did not answer). The step's log has its output.\n"
        )
        return
    paths = _lhr_paths()
    if not paths:
        REPORT_MD.write_text(
            "## 🚦 Core Web Vitals ⚠️ NO REPORT\n\n"
            "Lighthouse CI did not produce a report JSON under `.lighthouseci/`. "
            "Check the lhci output above for the cause.\n"
        )
        return
    runs: list[dict[str, float | None]] = []
    for lhr_path in paths:
        try:
            runs.append(_extract_metrics(json.loads(lhr_path.read_text())))
        except (OSError, json.JSONDecodeError) as e:
            REPORT_MD.write_text(
                f"## 🚦 Core Web Vitals ⚠️ PARSE ERROR\n\nCould not parse {lhr_path}: {e}\n"
            )
            return
    REPORT_MD.write_text(
        _build_report_md(
            url,
            _best_of(runs),
            _extract_report_url(output),
            overall_pass=lhci_exit == 0,
            thresholds=_thresholds(config_path),
            failures=_assertion_failures(),
        )
    )


# ── CLI entrypoint ───────────────────────────────────────────────


def run(args: list[str] | None = None) -> int:
    if not _npx_available():
        output.error("npx is not available. Install Node.js to run Lighthouse CI.")
        return 2

    parsed = _parse_args(args)
    url = _resolve_url(parsed.url_positional or parsed.url)
    if not url:
        output.error("CWV target URL is required")
        output._emit("Usage:")
        output._emit("  slopstopper run reliability:cwv -- --url https://your-site.example.com")
        output._emit("  CWV_URL=https://your-site slopstopper run reliability:cwv")
        return 2

    config_path = (
        Path(parsed.config) if parsed.config else templates.lighthouserc(prod=parsed.prod)
    )
    if not config_path.exists():
        output.error(f"Lighthouse CI config not found at {config_path}")
        return 2

    output.status("🚦", f"Running Core Web Vitals audit against: {url}")
    cmd = _build_cmd(url, str(config_path), config.get_bool("reliability.cwv.public_report"))
    started = time.time()
    rc, captured = _run_lhci(cmd)
    # lhci exits 1 both when an assertion failed (a verdict on the site) and
    # when Chrome never launched or collection aborted. Only the first
    # leaves a Lighthouse result written during this run.
    code = runner_exit(rc, ran=_audited_since(started))
    _write_report(url, captured, code, config_path)
    output.footer(REPORT_DIR, [REPORT_MD.name])
    return code


def _audited_since(started: float) -> bool:
    """True if lhci wrote a Lighthouse result during this run."""
    lhr = _latest_lhr_json()
    try:
        return lhr is not None and lhr.stat().st_mtime >= started - 1
    except OSError:
        return False
