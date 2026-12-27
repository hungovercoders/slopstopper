"""Project-shape profiles: presets over `workflows.disabled`.

Not every check applies to every repo. The ten browser-and-SEO
reliability checks (smoke, E2E, accessibility, Core Web Vitals, SEO, broken
links, llms.txt, robots.txt, sitemap) assume HTML, a DOM and a public
web surface. On an HTTP API they don't no-op. They build, serve and
audit nothing, and go red. On a library there is nothing to serve at
all.

A profile is a named preset that says which workflows a repo of that
shape should not carry:

    # .slopstopper.yml
    profile: api

The mapping lives in `data/profiles.json`; the installer resolves the
workflow set through this module, so there is one source of truth.

Profiles only ever SUBTRACT, and explicit config always wins:

    effective = (profile.disables − workflows.enabled) ∪ workflows.disabled

so `workflows.enabled` is the escape hatch for a repo that wants back
one check its profile drops (an API that does serve a docs site and
wants broken-links, say). An unset `profile:` resolves to the default
(`ui`).

A profile may also list `disables_without_api`: workflows it drops only
while the repo shows no API (see `api_signal`). `ui` uses it for the
four API checks, so a static site doesn't run jobs that check nothing,
and a UI with API routes gets them as soon as it has a spec, a server
framework or one of the API checks configured under `api.*`.

Configuration (.slopstopper.yml):

    profile: ui           # ui | api | library (default: ui)
    workflows:
      disabled: []        # adds to the profile's set
      enabled: []         # removes from the profile's set
"""

from __future__ import annotations

import json
import sys
from pathlib import Path, PurePosixPath

from slopstopper import config

PROFILES_PATH = Path(__file__).resolve().parent / "data" / "profiles.json"

# Fallback used only if the package data file is unreadable. A broken
# install should behave like `ui` (disable nothing) rather than silently
# switching checks off.
_FALLBACK = {"default": "ui", "profiles": {"ui": {"summary": "", "detail": "", "disables": []}}}

_cache: dict | None = None


# ── data access ──────────────────────────────────────────────────


def load() -> dict:
    """Parsed data/profiles.json, cached. Falls back to a `ui`-only table."""
    global _cache
    if _cache is None:
        try:
            _cache = json.loads(PROFILES_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _cache = _FALLBACK
    return _cache


def reload() -> None:
    """Drop the cached table (tests)."""
    global _cache
    _cache = None


def names() -> list[str]:
    """Profile names, default first then the rest alphabetically."""
    table = load()
    default = table.get("default", "ui")
    rest = sorted(n for n in table.get("profiles", {}) if n != default)
    return ([default] if default in table.get("profiles", {}) else []) + rest


def default_name() -> str:
    return str(load().get("default", "ui"))


def describe(name: str) -> dict | None:
    """The `{summary, detail, disables}` entry for a profile, or None."""
    return load().get("profiles", {}).get(name)


def without_api(name: str) -> list[str]:
    """Workflows the named profile drops only while the repo shows no API."""
    entry = describe(name) or {}
    return [str(w) for w in entry.get("disables_without_api", [])]


def expand(name: str) -> list[str] | None:
    """Workflow filenames the named profile disables, or None if unknown."""
    entry = describe(name)
    if entry is None:
        return None
    return [str(w) for w in entry.get("disables", [])]


# ── active profile + effective disabled set ──────────────────────


def active_name() -> str:
    """The repo's profile from .slopstopper.yml, or the default if unset.

    An unrecognised name resolves to the default rather than raising,
    because a typo should not quietly disable a different set of checks. It
    is warned about on stderr, with the message `validate()` builds.
    """
    raw = config.get("profile")
    name = str(raw).strip() if raw else ""
    if describe(name):
        return name
    _warn_unknown_once()
    return default_name()


_WARNED_UNKNOWN: set[str] = set()


def _warn_unknown_once() -> None:
    """Say on stderr that `profile:` is not a profile, once per name, so
    every command that resolves it (install, doctor, checks list) says so
    and not only `profile show`."""
    message = validate()
    if message and message not in _WARNED_UNKNOWN:
        _WARNED_UNKNOWN.add(message)
        print(f"⚠  {message}", file=sys.stderr)


def validate() -> str | None:
    """Error message if `profile:` names something unknown, else None."""
    raw = config.get("profile")
    if not raw:
        return None
    name = str(raw).strip()
    if describe(name):
        return None
    return (
        f"unknown profile {name!r} in .slopstopper.yml. "
        f"Expected one of: {', '.join(names())}. Falling back to {default_name()!r}."
    )


# The extensions a shipped workflow file can carry: `.yml`, or `.md` for the
# gh-aw doc-updater's source (its compiled half is `.lock.yml`).


def _config_list(key: str) -> set[str]:
    """A `workflows.*` list from config, normalised to workflow filenames.

    A bare name gets `.yml`; a name that already has an extension is kept
    as written, so `ss-hygiene-doc-updater.md` matches the shipped file
    and an adopter's `custom.yaml` is not turned into `custom.yaml.yml`.
    """
    out = set()
    for item in config.get_list(key):
        name = str(item).strip()
        if not name:
            continue
        if not _is_workflow_filename(name):
            # The installer deletes what `workflows.disabled` names, so an
            # entry with a path in it would reach outside the workflows
            # directory.
            print(
                f"⚠  slopstopper.config: {key} entry {name!r} is not a workflow file name"
                " (a name such as ss-security-dast-check.yml, with no path) and was ignored",
                file=sys.stderr,
            )
            continue
        out.add(name if PurePosixPath(name).suffix else f"{name}.yml")
    return out


def _is_workflow_filename(name: str) -> bool:
    """One file name, with no directory part and nothing that climbs out."""
    return "/" not in name and "\\" not in name and name not in (".", "..") and not name.startswith(".")


def effective_disabled() -> set[str]:
    """Workflow filenames this repo should not carry.

    ((profile.disables ∪ profile.disables_without_api if no API) − workflows.enabled) ∪ workflows.disabled

    `enabled` cancels the *profile's* contribution only. Listing the same
    workflow under both `disabled` and `enabled` is a contradiction, and
    the explicit disable wins: it's the adopter's direct instruction about
    this repo, where `enabled` is only a correction to a preset.
    """
    return (profile_disables() - _config_list("workflows.enabled")) | _config_list("workflows.disabled")


def profile_disables() -> set[str]:
    """The active profile's contribution, before workflows.enabled/disabled."""
    name = active_name()
    out = set(expand(name) or [])
    if not api_signal():
        out |= set(without_api(name))
    return out


# ── check → workflow mapping ─────────────────────────────────────
#
# Most check keys derive from their workflow filename by convention
# (`hygiene:complexity` → ss-hygiene-complexity-check.yml), but four
# don't, so the map is explicit and curated. Deriving by convention
# silently failed to match those four, which meant `slopstopper doctor`
# never skipped a tool for a disabled check that happened to be one of
# them (trivy for security:vulnerability:all, for instance).

CHECK_WORKFLOWS: dict[str, str] = {
    "hygiene:complexity": "ss-hygiene-complexity-check.yml",
    "hygiene:csp-exceptions": "ss-hygiene-csp-exceptions-check.yml",
    "hygiene:docs-accuracy": "ss-hygiene-docs-accuracy-check.yml",
    "hygiene:docs-size": "ss-hygiene-docs-size-check.yml",
    "hygiene:docs-structure": "ss-hygiene-docs-structure-check.yml",
    "hygiene:entry-files": "ss-hygiene-entry-files-check.yml",
    "hygiene:openapi": "ss-hygiene-openapi-check.yml",
    "hygiene:privacy": "ss-hygiene-privacy-check.yml",
    "reliability:accessibility": "ss-reliability-accessibility-check.yml",
    "reliability:agent-markdown": "ss-reliability-agent-markdown-check.yml",
    "reliability:api-health": "ss-reliability-api-health-check.yml",
    "reliability:api-latency": "ss-reliability-api-latency-check.yml",
    "reliability:broken-links": "ss-reliability-broken-links-check.yml",
    "reliability:cwv": "ss-reliability-core-web-vitals.yml",
    "reliability:llms-txt": "ss-reliability-llms-txt-check.yml",
    "reliability:robots-txt": "ss-reliability-robots-txt-check.yml",
    "reliability:seo": "ss-reliability-seo-check.yml",
    "reliability:sitemap": "ss-reliability-sitemap-check.yml",
    "reliability:smoke": "ss-reliability-smoke-tests.yml",
    "reliability:e2e": "ss-reliability-e2e-check.yml",
    "security:api-headers": "ss-security-api-headers-check.yml",
    "security:dast": "ss-security-dast-check.yml",
    "security:https": "ss-security-https-check.yml",
    "security:sast": "ss-security-sast-check.yml",
    "security:secrets": "ss-security-secrets-check.yml",
    "security:vulnerability:all": "ss-security-vulnerability-all-check.yml",
    "security:licences": "ss-security-licences-check.yml",
}


def workflow_for(check_name: str) -> str | None:
    """The workflow filename that fronts a check, or None if unmapped."""
    return CHECK_WORKFLOWS.get(check_name)


def check_is_disabled(check_name: str, disabled: set[str] | None = None) -> bool:
    """True if the workflow fronting `check_name` is in the disabled set."""
    workflow = workflow_for(check_name)
    if workflow is None:
        return False
    if disabled is None:
        disabled = effective_disabled()
    return workflow in disabled


# ── shape detection (advisory only) ──────────────────────────────
#
# The installer and the install skill use this to SUGGEST a profile. It
# never picks one: a curl-piped install is non-interactive, and a wrong
# silent pick (checks quietly off) is worse than the default superset
# (checks visibly red). When signals conflict, UI wins, because the
# superset errs toward running a check rather than skipping it.

_UI_MARKERS = (
    "astro.config.*",
    "next.config.*",
    "nuxt.config.*",
    "svelte.config.*",
    "remix.config.*",
    "gatsby-config.*",
    "angular.json",
    "hugo.toml",
    "_config.yml",
    "index.html",
    "public/**/*.html",
    "static/**/*.html",
    "app/**/*.html",
    "src/**/*.html",
    "site/**/*.html",
    "web/**/*.html",
)

_API_MARKERS = (
    "openapi.yaml",
    "openapi.yml",
    "openapi.json",
    "swagger.yaml",
    "swagger.yml",
    "swagger.json",
    "api/openapi.*",
    "docs/openapi.*",
    "spec/openapi.*",
    "proto/**/*.proto",
)

_MANIFESTS = (
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "go.mod",
    "Cargo.toml",
    "pom.xml",
    "build.gradle",
    "Gemfile",
    "composer.json",
    "setup.py",
)

# Dependency names that give the repo's shape away. Matched as substrings
# against the raw manifest text. That is crude, but a manifest is small
# and this only feeds a suggestion.
_UI_DEPS = (
    "astro",
    '"next"',
    "nuxt",
    "svelte",
    "react-dom",
    '"vue"',
    "@angular/core",
    "gatsby",
    "@remix-run",
    "@11ty/eleventy",
    "tailwindcss",
)

_API_DEPS = (
    "fastapi",
    "starlette",
    "uvicorn",
    "flask",
    "djangorestframework",
    "sanic",
    "aiohttp",
    "grpcio",
    "connexion",
    '"express"',
    "fastify",
    '"koa"',
    "@nestjs/core",
    "@hapi/hapi",
    "gin-gonic",
    "labstack/echo",
    "actix-web",
    '"axum"',
    "spring-boot-starter-web",
)


def _first_match(root: Path, patterns: tuple[str, ...]) -> str | None:
    """First path under `root` matching any glob, as a repo-relative string."""
    for pattern in patterns:
        for hit in root.glob(pattern):
            relative = hit.relative_to(root)
            # The parts under the repo, not of the repo's own location: a
            # repo checked out at …/build/site is not build output.
            if set(relative.parts) & {"node_modules", ".git", "dist", "build", ".ss", "coverage"}:
                continue
            return relative.as_posix()
    return None


def _manifest_texts(root: Path) -> list[tuple[str, str]]:
    """(filename, lowercased text) for each dependency manifest at the root."""
    out = []
    for name in _MANIFESTS:
        path = root / name
        if not path.is_file():
            continue
        try:
            out.append((name, path.read_text(encoding="utf-8", errors="replace").lower()))
        except OSError:
            continue
    return out


def _dep_match(manifests: list[tuple[str, str]], deps: tuple[str, ...]) -> str | None:
    """`<manifest> declares <dep>` for the first manifest/dep hit."""
    for filename, text in manifests:
        for dep in deps:
            if dep.lower() not in text:
                continue
            label = dep.strip('"')
            return f"{filename} declares {label}"
    return None


# Setting any of these configures an API check, which is the adopter
# saying there is an API. A bare `api:` block (the schema example's, say)
# with nothing filled in is not.
_API_CONFIG_KEYS = ("api.health.path", "api.latency.paths", "api.headers.paths", "api.openapi.spec")


def api_signal(root: Path | None = None) -> str | None:
    """Why the repo looks like it has an API, or None if it doesn't."""
    for key in _API_CONFIG_KEYS:
        if config.get(key):
            return f"{key} is set in .slopstopper.yml"
    root = Path(root) if root is not None else Path(".")
    hit = _first_match(root, _API_MARKERS) or _dep_match(_manifest_texts(root), _API_DEPS)
    return f"found {hit}" if hit else None


def detect(root: Path | None = None) -> tuple[str, str]:
    """Suggest a profile for the repo at `root`. Returns (name, reason).

    Advisory: the caller prints this, it does not apply it.
    """
    root = Path(root) if root is not None else Path(".")
    manifests = _manifest_texts(root)

    ui_hit = _first_match(root, _UI_MARKERS) or _dep_match(manifests, _UI_DEPS)
    if ui_hit:
        return "ui", f"found {ui_hit}"

    api_hit = _first_match(root, _API_MARKERS) or _dep_match(manifests, _API_DEPS)
    if api_hit:
        return "api", f"found {api_hit}"

    if manifests:
        return "library", f"found {manifests[0][0]} but no web or API surface"

    return default_name(), "no clear signal, so defaulting to the full check set"
