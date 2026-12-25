# Licence Inventory

📚 Docs · Security

[Docs](https://slopstopper.dev/docs.html) › [Security](https://slopstopper.dev/docs/security/index.html) › Licence Inventory

`security:licences` judges every dependency the lockfiles resolve to against the repo's licence allowlist, so a transitive package under a denied licence cannot sit in the tree unnoticed. It is the full-tree companion to the dependency review, which judges only what each PR adds.

## Quick Start

```sh
task ss:security:licences        # the whole resolved tree, against the policy
cat .ss/reports/licences/licences-report.md
```

## What it reads

| Ecosystem | Source of the tree | Needs |
| --- | --- | --- |
| npm | `package-lock.json` (lockfile version 2 or 3), at the root or one directory down; workspace packages are the repo's own code and are not judged | nothing installed: the lockfile records each package's `license` |
| Python | `python3 -m pip inspect` of the interpreter the project is installed into; the report names which | the project's runtime dependencies (from `[project.dependencies]`, `[tool.poetry.dependencies]` or `requirements.txt`), or the project itself, installed there; extras and Poetry groups count only with `include_dev` (a `.venv/` beside the manifest is used first, then `python3` on PATH). Only the declared dependencies and what they require (`Requires-Dist`, an `extra == "x"` requirement only where that extra was asked for) are judged; pip, a test runner or a linter sharing the environment is not. A manifest that declares nothing readable judges no environment |

`yarn.lock` and `pnpm-lock.yaml` carry no licence data and are reported as not judged. A repo with no manifest at all passes with nothing to say.

By default npm `devDependencies` are not judged, the same scope the dependency review fails on: they build and test the project and never ship, so their licences impose no obligation on what does. Set `security.licences.include_dev: true` to judge them too.

## The policy

`.github/dependency-review-config.yml`, which `install.sh` seeds, is the one policy file. Its `allow-licenses` (or `deny-licenses`) list is the rule and its `allow-dependencies-licenses` purls are the exemptions:

```yaml
allow-dependencies-licenses:
  # Build-time image library under the LGPL; the shipped site never links it.
  - pkg:npm/@img/sharp-libvips-linux-x64
  - pkg:pypi/some-package
```

A licence is judged as an SPDX expression (`MIT`, `(MIT OR Apache-2.0)`, `GPL-2.0-only WITH Classpath-exception-2.0`). The deprecated GNU forms most lockfiles still carry (`GPL-3.0`, `GPL-2.0+`) are read as their current ids, common free-text names in Python metadata (`Apache License 2.0`, `3-Clause BSD License`) as their SPDX id, and npm's `UNLICENSED` as an explicit refusal. Every id on the SPDX License List is a stated licence, so under an allowlist `CDDL-1.1` or `LGPL-2.0-or-later` is denied unless the policy allows it. A GNU family named without a version (`GPL`, `LGPL`, `AGPL`, `GFDL`) is denied when the allowlist holds no licence of that family. Several PyPI licence classifiers on one package are read as alternatives. Free text that is none of these (`BSD`, `Dual License`), and a package that states no licence, is **reported as unknown and never fails the run**, which is also how the dependency review treats a licence it cannot detect. The report lists them so a reader can look. The policy's lists may be block or flow form; a file with neither an allow nor a deny list is exit 2.

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | every judged licence is on the allowlist, or there was nothing to inventory |
| 1 | at least one package carries a licence outside the policy; the report names each |
| 2 | no policy file; a version-1 `package-lock.json` (no licence data; rewrite it with npm 7+); `pip inspect` missing (pip 22.2+); or a Python manifest whose declared dependencies are not installed in the inspected interpreter |

The last case is deliberate: an empty environment must never read as a clean tree. In CI the workflow installs a root-level `requirements.txt` or `pyproject.toml` into the job's Python first; a project one directory down adds its own `pip install` step to the workflow.

## Configuration

```yaml
security:
  licences:
    policy: .github/dependency-review-config.yml
    include_dev: false
    python: python3     # or a path, e.g. cli/.venv/bin/python
```

## When it fails

1. Read the report's "Outside the allowlist" table: package, version, ecosystem, licence.
2. If the package should go, replace it. If its licence is acceptable for this project, add its purl to `allow-dependencies-licenses` with a comment saying why; the dependency review honours the same line.
3. If the policy itself is wrong for the project, edit `allow-licenses`; both checks move together.

## Files

- `cli/slopstopper/checks/licences.py`, the check (stdlib only)
- `.github/workflows/ss-security-licences-check.yml`, the workflow
- `.ss/reports/licences/licences-report.{md,json}`, the reports
- [VULNERABILITY.md](https://slopstopper.dev/docs/security/vulnerability.html), the division of labour with the dependency review, Trivy and Dependabot

[Security](https://slopstopper.dev/docs/security/index.html) · [API Headers & CORS](https://slopstopper.dev/docs/security/api-headers.html) · [CSP exceptions](https://slopstopper.dev/docs/security/csp-exceptions.html) · [Dynamic Application Security Testing (DAST)](https://slopstopper.dev/docs/security/dast.html) · [HTTPS Redirect and HSTS](https://slopstopper.dev/docs/security/https.html) · [Licence Inventory](https://slopstopper.dev/docs/security/licences.html) · [Static Application Security Testing (SAST)](https://slopstopper.dev/docs/security/sast.html) · [Secrets Detection](https://slopstopper.dev/docs/security/secrets.html) · [Dependency Vulnerability Scanning](https://slopstopper.dev/docs/security/vulnerability.html)
