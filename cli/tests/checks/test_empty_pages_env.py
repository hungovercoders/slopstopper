"""An empty `<CHECK>_PAGES` is an unset one.

A workflow step that writes `X_PAGES: ${{ env.X_PAGES }}` sets the
variable to "" whenever the step that fills it was skipped, which is every
run against a deployed URL. The broken-links spec then had no page to
open and the run ended "No tests found", exit 2.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from slopstopper import discovery
from slopstopper.checks import _playwright, accessibility, broken_links, e2e, seo, smoke

REPO = Path(__file__).resolve().parents[3]
PAGES = "pages:\n  smoke:\n    - /\n    - /a\n  e2e:\n    - /\n    - /a\n  accessibility:\n    - /\n    - /a\n  broken_links:\n    - /\n    - /a\n  seo:\n    - /\n    - /a\n"


@pytest.mark.parametrize(("module", "name"), [
    (broken_links, "BROKEN_LINKS_PAGES"),
    (accessibility, "ACCESSIBILITY_PAGES"),
    (smoke, "SMOKE_PAGES"),
    (e2e, "E2E_PAGES"),
])
@pytest.mark.parametrize("empty", ["", "  "])
def test_an_empty_pages_variable_takes_the_configured_pages(isolated_cwd, write_config, monkeypatch, module, name, empty):
    write_config(PAGES)
    monkeypatch.setenv(name, empty)
    assert module._build_env("https://example.com", ci_mode=True)[name] == "/,/a"


@pytest.mark.parametrize(("module", "name"), [
    (broken_links, "BROKEN_LINKS_PAGES"),
    (accessibility, "ACCESSIBILITY_PAGES"),
    (smoke, "SMOKE_PAGES"),
    (e2e, "E2E_PAGES"),
])
def test_a_pages_variable_the_caller_set_wins(isolated_cwd, write_config, monkeypatch, module, name):
    write_config(PAGES)
    monkeypatch.setenv(name, "/preset")
    assert module._build_env("https://example.com", ci_mode=True)[name] == "/preset"


def test_seo_reads_an_empty_pages_variable_as_unset(isolated_cwd, write_config, monkeypatch):
    write_config(PAGES)
    monkeypatch.setenv("SEO_PAGES", "")
    assert seo._resolve_pages(None) == ["/", "/a"]
    monkeypatch.setenv("SEO_PAGES", "/preset")
    assert seo._resolve_pages(None) == ["/preset"]


def test_default_pages_leaves_an_empty_value_when_nothing_is_configured():
    env = {"X_PAGES": ""}
    _playwright.default_pages(env, "X_PAGES", None)
    assert env == {"X_PAGES": ""}, "the spec falls back to / itself"


@pytest.mark.parametrize("spec", ["smoke", "e2e", "accessibility", "broken-links"])
def test_a_spec_reads_an_empty_pages_variable_as_the_root(spec):
    text = (REPO / "cli/slopstopper/data/tests" / f"{spec}.spec.ts").read_text()
    assert re.search(r"process\.env\.[A-Z0-9_]+_PAGES \|\| '/'", text), "`??` keeps an empty string, which is no pages"
    assert not re.search(r"process\.env\.[A-Z0-9_]+_PAGES \?\?", text)


def test_no_workflow_step_names_a_pages_variable_from_the_job_environment():
    """`X_PAGES: ${{ env.X_PAGES }}` is "" when the step that fills it was
    skipped. `$GITHUB_ENV` already carries the value to later steps."""
    offenders = [
        f"{path.name}: {line.strip()}"
        for path in sorted((REPO / ".github/workflows").glob("*.yml"))
        for line in path.read_text().splitlines()
        if re.search(r"^\s*[A-Z0-9_]+_PAGES:\s*\$\{\{\s*env\.", line)
    ]
    assert offenders == []


def test_discovery_reads_an_empty_variable_as_unset(isolated_cwd, write_config, monkeypatch):
    write_config(PAGES)
    monkeypatch.setenv("BROKEN_LINKS_PAGES", "")
    assert discovery.pages_csv("broken_links") == "/,/a"
