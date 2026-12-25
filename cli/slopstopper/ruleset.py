"""A GitHub ruleset that requires the installed checks before a merge.

`slopstopper ruleset` writes `.github/rulesets/slopstopper.json`: a
repository ruleset on the default branch whose one rule,
`required_status_checks`, names the check each installed `ss-*.yml`
workflow reports on a pull request. The file is the body GitHub's
`POST /repos/{owner}/{repo}/rulesets` takes, and the ruleset page's
Import button takes it too. `--apply` creates or updates the ruleset
with `gh`, which needs admin rights on the repository.

The list is read from the workflows on disk, never from a fixed table: a
profile, a deleted workflow or an older suite each change what a pull
request reports, and a required check that never reports leaves every
pull request waiting for it. A workflow is left out, with the reason
printed, when its check cannot be relied on to report:

- it is not started by pull requests;
- the repo's profile or `workflows.disabled` switches it off;
- its pull-request trigger has a `paths:` filter, so it reports only on
  some pull requests (a job skipped by its own `if:` still reports);
- a job's name is computed (`${{ … }}`), comes from a matrix, or the job
  calls a reusable workflow, so the name GitHub shows is not the one in
  the file.

What slopstopper owns is the list of checks. Everything else in the file
(name, enforcement, bypass actors, conditions, the strict-policy switch,
other rules) is kept as found on a regenerate, and `--apply` on an
existing ruleset sends only the rules, with the list replaced, so a
bypass added in GitHub's settings survives. Required checks of your own
go in a ruleset of your own: GitHub applies every ruleset that matches.

Each check is pinned to the GitHub Actions app (`integration_id`), so a
commit status of the same name from another source does not satisfy it.
That id is github.com's; `--any-source` leaves it out for GitHub
Enterprise Server, and a regenerate keeps whichever the file has.

Exit codes:
  0: the file was written (or already matched); with --check, the file
     matches the installed workflows; with --apply, GitHub accepted it
  1: with --check, the file is out of date
  2: no installed workflow reports on pull requests, the file is
     missing (--check) or unreadable, or GitHub refused (--apply)
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from slopstopper import output, profiles, workflow_state

RULESET_PATH = Path(".github/rulesets/slopstopper.json")
WORKFLOWS_DIR = Path(".github/workflows")
RULESET_NAME = "slopstopper"
RULE_TYPE = "required_status_checks"
# The rule's parameter that holds the list has the same name as the rule.
CHECKS_KEY = "required_status_checks"
# What GitHub's create and update endpoints accept; an exported ruleset
# also carries read-only fields (id, source, links) they do not.
WRITABLE_FIELDS = ("name", "target", "enforcement", "bypass_actors", "conditions", "rules")

# The GitHub Actions app on github.com. Check runs from a workflow carry
# it (`check_runs[].app.id`); GitHub Enterprise Server assigns its own.
ACTIONS_APP_ID = 15368

PR_EVENTS = ("pull_request", "pull_request_target")

_KEY = re.compile(r"""^(\s*)(?:-\s+)?(?:"([^"]+)"|'([^']+)'|([A-Za-z_][\w.-]*))\s*:(.*)$""")
_ITEM = re.compile(r"""^(\s*)-\s+["']?([A-Za-z_][\w-]*)["']?\s*(?:#.*)?$""")


class RulesetError(RuntimeError):
    """The ruleset cannot be built, read or applied; the message says why."""


# ── reading a workflow file ──────────────────────────────────────
#
# The CLI is stdlib-only, so there is no YAML parser to hand. The three
# facts needed (the triggers, a `paths:` filter under the pull-request
# one, each job's id and name) sit at fixed depths of a workflow file, so
# they are read by indentation. Block scalars (`run: |`) are always
# deeper than the keys read here and never confuse it.


def _meaningful(lines: list[str]) -> list[str]:
    return [ln for ln in lines if ln.strip() and not ln.lstrip().startswith("#")]


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _scalar(value: str) -> str:
    """A YAML scalar as written after `key:`: quotes and a trailing comment removed."""
    value = value.strip()
    if value and value[0] in "\"'":
        end = value.find(value[0], 1)
        return value[1:end] if end > 0 else value[1:]
    return re.sub(r"\s+#.*$", "", value).strip()


def _top_blocks(text: str) -> dict[str, tuple[str, list[str]]]:
    """Each top-level key → (its inline value, the lines of its block)."""
    blocks: dict[str, tuple[str, list[str]]] = {}
    current: str | None = None
    for line in text.splitlines():
        match = _KEY.match(line) if line[:1] not in (" ", "\t", "#", "-") else None
        if match:
            current = match.group(2) or match.group(3) or match.group(4)
            blocks[current] = (match.group(5), [])
        elif current is not None:
            blocks[current][1].append(line)
    return blocks


def _children(lines: list[str]) -> list[tuple[str, str, list[str]]]:
    """The entries one level into a block: (name, inline value, their own lines).

    An entry is `name:` or a list item `- name`; its lines are those
    indented deeper, up to the next entry at the same depth.
    """
    body = _meaningful(lines)
    if not body:
        return []
    depth = _indent(body[0])
    out: list[tuple[str, str, list[str]]] = []
    for line in body:
        if _indent(line) == depth:
            key = _KEY.match(line)
            item = _ITEM.match(line)
            if key:
                out.append((key.group(2) or key.group(3) or key.group(4), key.group(5), []))
            elif item:
                out.append((item.group(2), "", []))
        elif out and _indent(line) > depth:
            out[-1][2].append(line)
    return out


def _triggers(blocks: dict[str, tuple[str, list[str]]]) -> dict[str, list[str]]:
    """Each event the workflow starts on → the lines of its filter block."""
    # YAML 1.1 reads a bare `on` as the boolean true, so some generators
    # quote it; the key regex takes either spelling.
    inline, lines = blocks.get("on", ("", []))
    inline = _scalar(inline) if not inline.strip().startswith("[") else inline.strip()
    if inline.startswith("["):
        return {name.strip().strip("\"'"): [] for name in inline.strip("[] ").split(",") if name.strip()}
    if inline:
        return {inline: []}
    return {name: body for name, _value, body in _children(lines)}


def _has_path_filter(lines: list[str]) -> bool:
    return any(name in ("paths", "paths-ignore") for name, _value, _body in _children(lines))


def _job_context(job_id: str, body: list[str]) -> tuple[str | None, str]:
    """(the check name GitHub shows for a job, why it can't be relied on).

    Exactly one of the two is meaningful: a name, or a reason with None.
    """
    fields = {name: value for name, value, _lines in _children(body)}
    if "uses" in fields:
        return None, f"job `{job_id}` calls a reusable workflow, whose checks are named by that workflow"
    if "strategy" in fields:
        return None, f"job `{job_id}` runs as a matrix, so GitHub adds the matrix values to its name"
    name = _scalar(fields.get("name", "")) or job_id
    if "${{" in name:
        return None, f"job `{job_id}` has a computed name"
    return name, ""


def read_workflow(path: Path) -> tuple[list[str], str]:
    """(the checks a workflow reports on every pull request, why it has none).

    A workflow that is not started by pull requests returns `([], "")`:
    there is nothing to say about it.
    """
    blocks = _top_blocks(path.read_text(encoding="utf-8"))
    triggers = _triggers(blocks)
    events = [event for event in PR_EVENTS if event in triggers]
    if not events:
        return [], ""
    if any(_has_path_filter(triggers[event]) for event in events):
        return [], "its pull-request trigger has a `paths:` filter, so it reports only on some pull requests"
    contexts: list[str] = []
    for job_id, _value, body in _children(blocks.get("jobs", ("", []))[1]):
        context, reason = _job_context(job_id, body)
        if context is None:
            return [], reason
        contexts.append(context)
    if not contexts:
        return [], "no job could be read from it"
    return contexts, ""


# ── the plan ─────────────────────────────────────────────────────


def plan(root: Path = Path("."), disabled: set[str] | None = None) -> dict:
    """What the installed workflows under `root` allow the ruleset to require.

    `required` is `[{context, workflow}]` in workflow order with each
    context once; `left_out` is `[{workflow, reason}]` for workflows that
    run on pull requests but whose check cannot be relied on. `disabled`
    is the set of workflow files the repo's profile and config switch
    off; by default it is read from the working directory's config.
    """
    off = profiles.effective_disabled() if disabled is None else disabled
    required: list[dict] = []
    left_out: list[dict] = []
    seen: set[str] = set()
    for path in sorted((root / WORKFLOWS_DIR).glob("ss-*.yml")):
        try:
            contexts, reason = read_workflow(path)
        except (OSError, UnicodeDecodeError) as exc:
            contexts, reason = [], f"it could not be read ({exc})"
        if path.name in off and (contexts or reason):
            contexts, reason = [], "the repo's profile or `workflows.disabled` switches it off"
        if reason:
            left_out.append({"workflow": path.name, "reason": reason})
        for context in contexts:
            if context not in seen:
                seen.add(context)
                required.append({"context": context, "workflow": path.name})
    return {"required": required, "left_out": left_out}


# ── the ruleset document ─────────────────────────────────────────


def new_ruleset() -> dict:
    """The ruleset slopstopper creates when a repo has none: active, on the
    default branch, no bypass, no other rule."""
    return {
        "name": RULESET_NAME,
        "target": "branch",
        "enforcement": "active",
        "bypass_actors": [],
        "conditions": {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "rules": [],
    }


def _status_rule(ruleset: dict) -> dict | None:
    for rule in ruleset.get("rules") or []:
        if isinstance(rule, dict) and rule.get("type") == RULE_TYPE:
            return rule
    return None


def contexts_of(ruleset: dict | None) -> list[str]:
    """The checks a ruleset requires, in its own order."""
    rule = _status_rule(ruleset or {})
    checks = ((rule or {}).get("parameters") or {}).get(CHECKS_KEY) or []
    return [str(check.get("context")) for check in checks if isinstance(check, dict) and check.get("context")]


def pins_source(ruleset: dict) -> bool | None:
    """Whether the ruleset's checks name the app they must come from; None
    when it has no check to tell by."""
    rule = _status_rule(ruleset)
    checks = ((rule or {}).get("parameters") or {}).get(CHECKS_KEY) or []
    if not checks:
        return None
    return any(isinstance(check, dict) and "integration_id" in check for check in checks)


def with_checks(ruleset: dict, contexts: list[str], pin_source: bool = True) -> dict:
    """A copy of `ruleset` whose required-status-checks rule lists exactly
    `contexts`. Every other field, and the rule's other parameters, are
    kept as they are; the rule is added when the ruleset has none."""
    merged = json.loads(json.dumps(ruleset))
    rules = merged.setdefault("rules", [])
    rule = _status_rule(merged)
    if rule is None:
        rule = {"type": RULE_TYPE, "parameters": {"strict_required_status_checks_policy": False}}
        rules.append(rule)
    parameters = rule.setdefault("parameters", {})
    parameters.setdefault("strict_required_status_checks_policy", False)
    parameters[CHECKS_KEY] = [
        {"context": context, "integration_id": ACTIONS_APP_ID} if pin_source else {"context": context}
        for context in contexts
    ]
    return merged


def render(ruleset: dict) -> str:
    return json.dumps(ruleset, indent=2, ensure_ascii=False) + "\n"


def read_file(path: Path) -> dict | None:
    """The ruleset file's content, or None when there is no file."""
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise RulesetError(f"{path.as_posix()} is not readable JSON ({exc}). Fix or delete it and run again.") from exc
    if not isinstance(data, dict):
        raise RulesetError(f"{path.as_posix()} does not hold a ruleset object. Fix or delete it and run again.")
    return data


def build(root: Path = Path("."), path: Path = RULESET_PATH, any_source: bool | None = None) -> dict:
    """Work out the ruleset for `root` without writing anything.

    Returns `{path, ruleset, text, exists, changed, required, left_out,
    added, removed}`; the last two are the checks the existing file lacks
    and the ones it requires that no installed workflow reports.
    `any_source` True or False forces the choice; None keeps what the
    existing file does and pins the source in a new one.
    """
    found = plan(root)
    if not found["required"]:
        raise RulesetError(
            f"no ss-*.yml workflow under {WORKFLOWS_DIR.as_posix()} reports on every pull request, "
            "so there is nothing to require. Run `slopstopper install` first."
        )
    target = root / path
    existing = read_file(target)
    base = existing if existing is not None else new_ruleset()
    if any_source is None:
        pin = pins_source(base)
        pin = True if pin is None else pin
    else:
        pin = not any_source
    contexts = [row["context"] for row in found["required"]]
    before = contexts_of(existing)
    ruleset = with_checks(base, contexts, pin_source=pin)
    text = render(ruleset)
    return {
        "path": path.as_posix(),
        "ruleset": ruleset,
        "text": text,
        "exists": existing is not None,
        "changed": existing is None or target.read_text(encoding="utf-8") != text,
        "required": found["required"],
        "left_out": found["left_out"],
        "added": [context for context in contexts if context not in before] if existing is not None else [],
        "removed": [context for context in before if context not in contexts],
    }


def write(root: Path, built: dict) -> None:
    target = root / built["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(built["text"], encoding="utf-8")


def refresh_existing(root: Path) -> str:
    """Bring a ruleset file an adopter already has into step with the
    workflows on disk. Returns `absent`, `current`, `updated`, or
    `failed: <why>`; a repo without the file is left without one."""
    if not (root / RULESET_PATH).is_file():
        return "absent"
    try:
        built = build(root)
    except RulesetError as exc:
        return f"failed: {exc}"
    if not built["changed"]:
        return "current"
    write(root, built)
    return "updated"


# ── applying it on GitHub ────────────────────────────────────────


def _gh_api(*args: str, payload: dict | None = None) -> subprocess.CompletedProcess[str]:
    cmd = ["gh", "api", *args]
    if payload is not None:
        cmd += ["--input", "-"]
    return subprocess.run(
        cmd, input=json.dumps(payload) if payload is not None else None,
        capture_output=True, text=True, check=False, timeout=60,
    )


def _refusal(action: str, result: subprocess.CompletedProcess[str]) -> RulesetError:
    detail = (result.stderr or result.stdout or "").strip().splitlines()
    said = detail[-1] if detail else f"gh exited {result.returncode}"
    return RulesetError(
        f"GitHub would not {action}: {said}\n"
        "Rulesets need admin rights on the repository, and a private repository needs a paid plan. "
        f"The file is still good: import {RULESET_PATH.as_posix()} under Settings → Rules → Rulesets."
    )


def disabled_workflows(required: list[dict]) -> list[dict]:
    """The required checks' workflows GitHub has switched off: such a
    workflow runs on no trigger, so its check would never report."""
    rows = workflow_state.disabled_ss_workflows() or []
    needed = {row["workflow"] for row in required}
    return [row for row in rows if Path(str(row.get("path", ""))).name in needed]


def _live_ruleset(name: str) -> dict | None:
    """The repository's own ruleset called `name`, in full, or None."""
    listing = _gh_api("repos/{owner}/{repo}/rulesets?per_page=100&includes_parents=false")
    if listing.returncode != 0:
        raise _refusal("list the repository's rulesets", listing)
    try:
        rows = json.loads(listing.stdout or "[]")
    except ValueError as exc:
        raise RulesetError(f"GitHub's list of rulesets could not be read ({exc})") from exc
    for row in rows if isinstance(rows, list) else []:
        if isinstance(row, dict) and row.get("name") == name and row.get("source_type", "Repository") == "Repository":
            one = _gh_api(f"repos/{{owner}}/{{repo}}/rulesets/{row.get('id')}")
            if one.returncode != 0:
                raise _refusal(f"read the `{name}` ruleset", one)
            return json.loads(one.stdout)
    return None


def apply(built: dict) -> str:
    """Create the ruleset on GitHub, or update the list of checks in the one
    already there. Returns `created` or `updated`."""
    if shutil.which("gh") is None:
        raise RulesetError(
            "`gh` is not installed, so the ruleset cannot be applied from here. "
            f"Import {built['path']} under Settings → Rules → Rulesets instead."
        )
    off = disabled_workflows(built["required"])
    if off:
        names = ", ".join(f"{Path(str(row.get('path'))).name} ({workflow_state.enable_command(row)})" for row in off)
        raise RulesetError(
            f"GitHub has switched off {len(off)} of the workflows this ruleset would require, so their checks "
            f"would never report and every pull request would wait: {names}. Enable them, then apply again."
        )
    ruleset = built["ruleset"]
    contexts = [row["context"] for row in built["required"]]
    try:
        live = _live_ruleset(str(ruleset.get("name") or RULESET_NAME))
        if live is None:
            body = {field: ruleset[field] for field in WRITABLE_FIELDS if field in ruleset}
            created = _gh_api("-X", "POST", "repos/{owner}/{repo}/rulesets", payload=body)
            if created.returncode != 0:
                raise _refusal("create the ruleset", created)
            return "created"
        merged = with_checks(live, contexts, pin_source=bool(pins_source(ruleset)))
        updated = _gh_api("-X", "PUT", f"repos/{{owner}}/{{repo}}/rulesets/{live.get('id')}", payload={"rules": merged["rules"]})
        if updated.returncode != 0:
            raise _refusal("update the ruleset", updated)
        return "updated"
    except (OSError, subprocess.TimeoutExpired, ValueError) as exc:
        raise RulesetError(f"GitHub could not be reached through gh ({exc})") from exc


# ── the command ──────────────────────────────────────────────────


def _print_plan(built: dict) -> None:
    output._emit(f"   {len(built['required'])} check(s) required before a merge into the default branch:")
    width = max(len(row["context"]) for row in built["required"])
    for row in built["required"]:
        output._emit(f"     {row['context']:<{width}}   {row['workflow']}")
    if built["left_out"]:
        output.blank()
        output._emit(f"   {len(built['left_out'])} workflow(s) run on pull requests but are not required:")
        for row in built["left_out"]:
            output._emit(f"     {row['workflow']}: {row['reason']}")


def _print_difference(built: dict) -> None:
    for context in built["added"]:
        output._emit(f"     + {context}")
    for context in built["removed"]:
        output._emit(f"     - {context}")


def _check_only(built: dict, as_json: bool = False) -> int:
    # With --json the verdict is in the object; nothing else may reach stdout.
    if not built["exists"]:
        output.status("❌", f"{built['path']} does not exist, so there is nothing to compare. `slopstopper ruleset` writes it.", force=not as_json)
        return 2
    if built["changed"]:
        output.status("❌", f"{built['path']} is out of date with the installed workflows:", force=not as_json)
        _print_difference(built)
        output._emit("   Run `slopstopper ruleset` to rewrite it, then `slopstopper ruleset --apply` (or import it again).")
        return 1
    output.success(f"{built['path']} matches the installed workflows ({len(built['required'])} required checks).")
    return 0


def _write_and_apply(built: dict, apply_it: bool) -> tuple[int, str | None]:
    """Write the file when it changed and apply it when asked.
    Returns (exit code, `created`/`updated`/None)."""
    if built["changed"]:
        write(Path("."), built)
        output.success(f"{'Updated' if built['exists'] else 'Wrote'} {built['path']}")
        _print_difference(built)
    else:
        output.success(f"{built['path']} already matches the installed workflows")
    _print_plan(built)
    output.blank()
    if not apply_it:
        output._emit("   Nothing on GitHub has changed. To put it in force (admin rights needed):")
        output._emit("     slopstopper ruleset --apply")
        output._emit(f"   or import {built['path']} under Settings → Rules → Rulesets.")
        return 0, None
    result = apply(built)
    output.success(f"Ruleset `{built['ruleset'].get('name')}` {result} on GitHub")
    if result == "updated":
        output._emit("   Only its list of required checks was sent; its other settings are as they were.")
    return 0, result


def command(check: bool = False, apply_it: bool = False, source: str | None = None, as_json: bool = False) -> int:
    """`slopstopper ruleset`: write, compare or apply the ruleset. See the
    module docstring for the exit codes."""
    any_source = None if source is None else source == "any"
    quiet_before = output.QUIET
    if as_json:
        output.set_quiet(True)
    try:
        built = build(Path("."), any_source=any_source)
        if check:
            code, applied = _check_only(built, as_json), None
        else:
            code, applied = _write_and_apply(built, apply_it)
    except RulesetError as exc:
        if as_json:
            print(json.dumps({"error": str(exc)}))
        else:
            output.error(str(exc))
        return 2
    finally:
        output.set_quiet(quiet_before)
    if as_json:
        print(json.dumps({
            "path": built["path"],
            "exists": built["exists"],
            "current": not built["changed"],
            "written": built["changed"] and not check,
            "applied": applied,
            "required": built["required"],
            "left_out": built["left_out"],
            "added": built["added"],
            "removed": built["removed"],
        }, indent=2))
    return code
