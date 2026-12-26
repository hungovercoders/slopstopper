"""A single value where a list is expected is a list of one, in every check.

`ignore_paths: /internal/*` used to be walked a character at a time: the
`*` became a glob of its own, every path was ignored and the check passed
having compared nothing. `paths: /cors-wild` probed `/`, `c`, `o`, `r`…
and never the endpoint.
"""

from __future__ import annotations

import pytest

from slopstopper import discovery
from slopstopper.checks import (
    _docs, api_headers, api_health, api_latency, complexity, docs_accuracy, openapi, privacy, sitemap,
)


def _options(module, key: str):
    resolve = getattr(module, "_resolve_options", None) or module._resolve_opts
    return resolve(module._parse_args([]))[key]


@pytest.mark.parametrize(
    ("yaml", "read", "expected"),
    [
        ("api:\n  openapi:\n    ignore_paths: /internal/*\n", lambda: _options(openapi, "ignore_paths"), ["/internal/*"]),
        ("api:\n  headers:\n    paths: /cors-wild\n", lambda: _options(api_headers, "paths"), ["/cors-wild"]),
        ("api:\n  headers:\n    allowed_origins: https://app.example.com\n",
         lambda: _options(api_headers, "allowed_origins"), ["https://app.example.com"]),
        ("api:\n  latency:\n    paths: /orders\n", lambda: _options(api_latency, "paths"), ["/orders"]),
        ("api:\n  health:\n    require_fields: status\n", lambda: _options(api_health, "require_fields"), ["status"]),
        ("reliability:\n  sitemap:\n    ignore_paths: /drafts/*\n",
         lambda: _options(sitemap, "ignore_paths"), ["/drafts/*"]),
        ("reliability:\n  sitemap:\n    llms_ignore_paths: /legal\n",
         lambda: _options(sitemap, "llms_ignore_paths"), ["/legal"]),
        ("hygiene:\n  docs_accuracy:\n    ignore_refs: vendor/*\n", docs_accuracy._ignored_ref_patterns, ["vendor/*"]),
        ("hygiene:\n  docs:\n    exclude: docs/old/**\n", _docs.exclude_patterns, ["docs/old/**"]),
    ],
)
def test_a_single_value_is_a_list_of_one(write_config, yaml, read, expected):
    write_config(yaml)
    assert list(read()) == expected


def test_a_single_complexity_exclude_is_one_pattern(write_config):
    write_config("hygiene:\n  complexity:\n    exclude: generated/*\n")
    assert complexity._excludes()[-1] == "generated/*"
    assert len(complexity._excludes()) == len(complexity.DEFAULT_EXCLUDES) + 1


def test_a_single_cross_cutting_path_matches_only_itself(write_config):
    """Walked by character, `src/*.css` became the globs `*` and friends,
    so every changed file counted as cross-cutting and every page was audited."""
    write_config("reliability:\n  coverage:\n    cross_cutting_paths: src/*.css\n")
    assert discovery._any_cross_cutting_change(["README.md"]) is None
    assert discovery._any_cross_cutting_change(["src/site.css"]) == "src/site.css"


def test_a_single_privacy_host_is_one_name(write_config, tmp_path):
    write_config("privacy:\n  hosts: Fastly\n")
    page = tmp_path / "privacy.html"
    page.write_text("<p>This site is hosted on Fastly. Last checked 2026-10-24.</p>")
    issues, _ = privacy._evaluate(tmp_path, page, None, [])
    assert issues == []
    page.write_text("<p>This site is hosted somewhere. Last checked 2026-10-24.</p>")
    issues, _ = privacy._evaluate(tmp_path, page, None, [])
    assert len(issues) == 1 and "Fastly" in str(issues[0])
