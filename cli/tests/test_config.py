"""Smoke tests for the .slopstopper.yml subset parser."""

from __future__ import annotations

from slopstopper import config


def test_missing_file_returns_default(isolated_cwd):
    assert config.get("hygiene.docs_size.max_files", 25) == 25
    assert config.get("anything.at.all") is None


def test_top_level_scalar(write_config):
    write_config("answer: '42'\n")
    assert config.get("answer") == "42"


def test_nested_dot_path(write_config):
    write_config(
        "hygiene:\n"
        "  docs_size:\n"
        "    max_files: 10\n"
    )
    assert config.get("hygiene.docs_size.max_files") == "10"
    assert config.get("hygiene.docs_size.missing", "fallback") == "fallback"


def test_inline_list(write_config):
    write_config("workflows:\n  disabled: [foo, bar]\n")
    assert config.get("workflows.disabled") == ["foo", "bar"]


def test_block_list(write_config):
    write_config(
        "workflows:\n"
        "  disabled:\n"
        "    - foo\n"
        "    - bar\n"
    )
    assert config.get("workflows.disabled") == ["foo", "bar"]


def test_null_value_returns_default(write_config):
    write_config("headers:\n  source: null\n")
    assert config.get("headers.source", "fallback") == "fallback"


def test_comment_stripping(write_config):
    write_config("answer: '42'  # inline comment\n# whole-line comment\n")
    assert config.get("answer") == "42"


# ── comment handling ─────────────────────────────────────────────


def test_hash_inside_a_value_is_not_a_comment(write_config):
    """Real YAML: `#` starts a comment only after whitespace.

    Without this an unquoted URL fragment was silently dropped, and the
    check audited a different, valid-looking URL.
    """
    write_config("urls:\n  production: https://example.com/#anchor\n")
    assert config.get("urls.production") == "https://example.com/#anchor"


def test_hash_after_whitespace_is_a_comment(write_config):
    write_config("urls:\n  production: https://example.com/  # prod\n")
    assert config.get("urls.production") == "https://example.com/"


def test_hash_in_quotes_is_kept(write_config):
    write_config("tag: '#42'\n")
    assert config.get("tag") == "#42"


# ── typed accessors ──────────────────────────────────────────────
#
# The parser never coerces. These are the one place that does.


def test_scalars_come_back_as_strings(write_config):
    """Documents the parser contract the typed accessors exist for."""
    write_config("num: 200\nflag: true\nquoted: \"false\"\n")
    assert config.get("num") == "200"
    assert config.get("flag") is True
    assert config.get("quoted") == "false"


def test_get_int_coerces_and_falls_back(write_config):
    write_config("hygiene:\n  complexity:\n    max_ccn: 20\n    bad: fifteen\n")
    assert config.get_int("hygiene.complexity.max_ccn", 15) == 20
    assert config.get_int("hygiene.complexity.bad", 15) == 15
    assert config.get_int("hygiene.complexity.missing", 15) == 15
    assert config.get_int("hygiene.complexity.missing") is None


def test_get_int_does_not_treat_a_boolean_as_one(write_config):
    write_config("n: true\n")
    assert config.get_int("n", 7) == 7


def test_get_bool_understands_quoted_and_word_spellings(write_config):
    """`bool("false")` is True, the footgun every hand-rolled bool() had."""
    write_config(
        "a: \"false\"\nb: 'no'\nc: off\nd: 0\ne: yes\nf: TRUE\ng: 1\nh: maybe\n"
    )
    assert config.get_bool("a", True) is False
    assert config.get_bool("b", True) is False
    assert config.get_bool("c", True) is False
    assert config.get_bool("d", True) is False
    assert config.get_bool("e", False) is True
    assert config.get_bool("f", False) is True
    assert config.get_bool("g", False) is True
    assert config.get_bool("h", True) is True  # unrecognised → default
    assert config.get_bool("missing", True) is True


def test_get_str(write_config):
    write_config("map_path: docs/index.md\nempty: null\n")
    assert config.get_str("map_path", "x") == "docs/index.md"
    assert config.get_str("empty", "x") == "x"
    assert config.get_str("missing", "x") == "x"


# ── outside the subset: warn, never silently skip ────────────────


def test_tab_indented_block_warns_and_is_ignored(write_config, capsys):
    write_config("hygiene:\n\tdocs_size:\n\t\tmax_files: 10\n")
    assert config.get("hygiene.docs_size.max_files", 25) == 25
    err = capsys.readouterr().err
    assert ".slopstopper.yml:2" in err
    assert "tab indentation" in err


def test_inline_map_is_a_raw_string(write_config):
    """Not supported; documented so nobody relies on it by accident."""
    write_config("m: {a: 1}\n")
    assert config.get("m") == "{a: 1}"


def test_a_block_scalar_is_warned_about_once_and_reads_as_unset(write_config, capsys):
    """The indicator is not the value, and the body's lines are not keys."""
    write_config("desc: >\n  folded line one\n  folded line two\nnotes: |\n  foo: bar\nprofile: api\n")
    assert config.get("desc", "fallback") == "fallback"
    assert config.get("notes") is None
    assert config.get("foo") is None
    assert config.get("profile") == "api"
    err = capsys.readouterr().err
    assert err.count("block scalar is not supported") == 2
    assert ":1 " in err and ":4 " in err and "folded line" not in err


def test_supported_shapes_produce_no_warning(write_config, capsys):
    write_config(
        "# comment\n"
        "profile: ui\n"
        "urls:\n"
        "  production: https://example.com\n"
        "  preview:\n"
        "pages:\n"
        "  smoke: /,/a.html\n"
        "workflows:\n"
        "  disabled: []\n"
        "  enabled:\n"
        "    - one\n"
        "    - two\n"
        "api:\n"
        "  health:\n"
        "    expect_fields:\n"
        "      # status: ok\n"
    )
    config.get("profile")
    assert capsys.readouterr().err == ""


def test_the_shipped_example_config_parses_without_warnings(isolated_cwd, capsys):
    """`.slopstopper.yml.example` is the schema reference, so it must be in-subset."""
    from pathlib import Path

    example = Path(__file__).resolve().parents[2] / ".slopstopper.yml.example"
    (isolated_cwd / ".slopstopper.yml").write_text(example.read_text())
    config.reload()
    assert config.get("profile") == "ui"
    assert capsys.readouterr().err == ""


def test_document_markers_are_not_warned_about(write_config, capsys):
    write_config("---\nprofile: ui\n...\n")
    assert config.get("profile") == "ui"
    assert capsys.readouterr().err == ""


def test_apostrophe_inside_a_plain_scalar_does_not_swallow_the_comment(write_config):
    write_config("desc: don't panic # comment\nname: O'Brien # c\ntitle: \"a # b\" # real\n")
    assert config.get("desc") == "don't panic"
    assert config.get("name") == "O'Brien"
    assert config.get("title") == "a # b"


def test_get_int_warns_when_set_but_not_a_number(write_config, capsys):
    write_config("hygiene:\n  complexity:\n    max_ccn: fifteen\n")
    assert config.get_int("hygiene.complexity.max_ccn", 15) == 15
    err = capsys.readouterr().err
    assert "hygiene.complexity.max_ccn" in err and "fifteen" in err and "not an integer" in err


def test_get_bool_warns_when_set_but_not_a_boolean(write_config, capsys):
    write_config("hygiene:\n  entry_files:\n    require_map_pointer: maybe\n")
    assert config.get_bool("hygiene.entry_files.require_map_pointer", True) is True
    err = capsys.readouterr().err
    assert "require_map_pointer" in err and "maybe" in err and "not a boolean" in err


def test_typed_accessors_are_silent_when_the_key_is_simply_unset(write_config, capsys):
    write_config("profile: ui\n")
    assert config.get_int("hygiene.complexity.max_ccn", 15) == 15
    assert config.get_bool("hygiene.entry_files.require_map_pointer", True) is True
    assert capsys.readouterr().err == ""


def test_a_block_list_at_the_same_indent_as_its_key(write_config, capsys):
    """`key:` then `- item` with no extra indent is valid YAML and what many
    formatters write. It used to read as an empty list, silently."""
    write_config(
        "workflows:\n"
        "  disabled:\n"
        "  - ss-security-dast-check.yml\n"
        "  - ss-reliability-seo-check.yml\n"
        "  enabled:\n"
        "  - ss-hygiene-openapi-check.yml\n"
        "profile: api\n"
    )
    assert config.get("workflows.disabled") == [
        "ss-security-dast-check.yml", "ss-reliability-seo-check.yml",
    ]
    assert config.get("workflows.enabled") == ["ss-hygiene-openapi-check.yml"]
    assert config.get("profile") == "api"
    assert capsys.readouterr().err == ""


def test_a_top_level_block_list_at_the_same_indent_as_its_key(write_config, capsys):
    write_config("exclude:\n- a\n- b\nprofile: ui\n")
    assert config.get("exclude") == ["a", "b"]
    assert config.get("profile") == "ui"
    assert capsys.readouterr().err == ""


def test_a_key_after_a_same_indent_list_is_a_sibling_not_an_item(write_config):
    write_config("hygiene:\n  complexity:\n    exclude:\n    - gen/*\n    max_ccn: 20\n")
    assert config.get("hygiene.complexity.exclude") == ["gen/*"]
    assert config.get("hygiene.complexity.max_ccn") == "20"


def test_a_list_item_with_no_list_to_join_is_warned_about(write_config, capsys):
    """A dropped item leaves its key reading as empty, so it is never silent."""
    write_config("profile: ui\n- stray\n")
    assert config.get("profile") == "ui"
    err = capsys.readouterr().err
    assert ":2 " in err and "'- stray'" in err


def test_an_inline_mapping_is_warned_about(write_config, capsys):
    """`complexity: {max_ccn: 20}` used to leave max_ccn unset without a word."""
    write_config("hygiene:\n  complexity: {max_ccn: 20}\n")
    assert config.get("hygiene.complexity.max_ccn") is None
    err = capsys.readouterr().err
    assert ":2 " in err and "inline mapping is not supported" in err


def test_anchors_and_aliases_are_warned_about(write_config, capsys):
    write_config("a: &x 5\nb: *x\n")
    config.get("a")
    err = capsys.readouterr().err
    assert err.count("anchors and aliases are not supported") == 2


def test_a_glob_that_starts_with_a_star_is_not_an_alias(write_config, capsys):
    write_config("pattern: *.md\nother: **/*.js\n")
    assert config.get("pattern") == "*.md"
    assert config.get("other") == "**/*.js"
    assert capsys.readouterr().err == ""


def test_a_comma_inside_quotes_or_braces_does_not_split_an_inline_list(write_config):
    write_config('exclude: ["**/*.{js,ts}", "b"]\nplain: [src/*.{a,b}, \'x, y\', z]\n')
    assert config.get("exclude") == ["**/*.{js,ts}", "b"]
    assert config.get("plain") == ["src/*.{a,b}", "x, y", "z"]


def test_a_list_of_mappings_is_warned_about_once(write_config, capsys):
    write_config("items:\n  - name: a\n    path: /x\n  - name: b\n    path: /y\nprofile: ui\n")
    assert config.get("profile") == "ui"
    err = capsys.readouterr().err
    assert err.count("list of mappings is not supported") == 2
    assert "path:" not in err


def test_a_url_in_a_list_is_not_a_mapping(write_config, capsys):
    write_config("urls:\n  - https://example.com/a\n  - http://localhost:8080\n")
    assert config.get("urls") == ["https://example.com/a", "http://localhost:8080"]
    assert capsys.readouterr().err == ""


def test_get_list_takes_a_single_value_as_a_list_of_one(write_config):
    write_config("workflows:\n  disabled: ss-security-dast-check.yml\n  enabled: [a, b]\n")
    assert config.get_list("workflows.disabled") == ["ss-security-dast-check.yml"]
    assert config.get_list("workflows.enabled") == ["a", "b"]
    assert config.get_list("workflows.missing") == []
    assert config.get_list("workflows.missing", ["x"]) == ["x"]


def test_get_list_warns_when_the_key_holds_a_mapping(write_config, capsys):
    write_config("workflows:\n  disabled:\n    a: 1\n")
    assert config.get_list("workflows.disabled") == []
    assert "workflows.disabled should be a list" in capsys.readouterr().err


def test_a_file_that_is_not_utf8_is_read_not_raised(isolated_cwd):
    """A Latin-1 byte in a comment used to be a UnicodeDecodeError traceback."""
    (isolated_cwd / ".slopstopper.yml").write_bytes(b"# caf\xe9\nprofile: api\n")
    config.reload()
    assert config.get("profile") == "api"


def test_a_byte_order_mark_does_not_hide_the_first_key(isolated_cwd):
    (isolated_cwd / ".slopstopper.yml").write_bytes(b"\xef\xbb\xbfprofile: api\n")
    config.reload()
    assert config.get("profile") == "api"
