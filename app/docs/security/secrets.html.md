# Secrets Detection

📚 Docs · Security

[Docs](https://slopstopper.dev/docs.html) › [Security](https://slopstopper.dev/docs/security/index.html) › Secrets Detection

**Gitleaks** scans your source and your git history for committed credentials, API keys and other secrets.

## Quick Start

### Run Analysis Locally

```sh
task ss:security:secrets
```

### What You Get Automatically

- ✅ PR comments with secrets detection report
- ✅ Merge blocking if any secrets are detected
- ✅ GitHub issues on main branch if secrets land there

### Common Issues

| Problem | Solution |
| --- | --- |
| Workflow not triggering? | Check workflow is at `.github/workflows/ss-security-secrets-check.yml` |
| False positives? | Add a `.gitleaks.toml` allowlist (see below) |
| Don't want secrets checks? | Delete `.github/workflows/ss-security-secrets-check.yml` |

---

## Overview

What secrets detection checks: **hardcoded credentials** such as API keys, tokens, passwords, private keys and other sensitive values in source code files and git history.

The secrets workflow:

- ✅ Runs automatically on every PR to `main` and push to `main`
- ✅ Scans every commit in the git history with Gitleaks. Uncommitted changes are not read, and with no commit to scan the check exits 2 (could not run), never clean
- ✅ Posts findings as PR comments
- ✅ Creates GitHub issues when secrets land on `main`
- ✅ Fails PRs whenever secrets are detected (always blocking)
- ✅ Never writes the credential to disk, because gitleaks runs with `--redact` and the check strips `Secret` / `Match` / `Line` / `Message` (a commit message can quote the value) plus author PII before anything reads the JSON; rule, file, line number and commit survive. A report that can't be parsed is scrubbed and fails the check rather than reading as "no findings". CI artifacts are downloadable by anyone with read access, so a check that contains a leak must not widen its audience

## Files Involved

| File | Purpose |
| --- | --- |
| `.github/workflows/ss-security-secrets-check.yml` | GitHub Actions workflow |
| `Taskfile.ss.yml` (`secrets` task) | Local task runner shim → `slopstopper run security:secrets` |
| `cli/slopstopper/checks/secrets.py` | Check implementation (subprocess-invokes Gitleaks, renders MD report) |
| `.gitignore` | Excludes `.ss/reports/secrets/` |

## Suppressing False Positives

Create a `.gitleaks.toml` in the project root to allowlist known false positives:

```toml
[allowlist]
description = "Project allowlist"

# Allowlist a specific file
paths = [
  '''tests/fixtures/.*'''
]

# Allowlist a specific pattern (e.g. a test key)
regexes = [
  '''AKIAIOSFODNN7EXAMPLE'''
]

# Allowlist a specific commit
commits = [
  "abc123def456"
]
```

## If Secrets Are Detected

Act immediately:

1. **Revoke** the exposed credential (rotate API keys, invalidate tokens)
2. **Remove** the secret from the codebase
3. **Clean git history** if the secret was committed:

   ```sh
   git filter-branch --force --index-filter \
     "git rm --cached --ignore-unmatch path/to/file" \
     --prune-empty --tag-name-filter cat -- --all
   ```

   Or use [BFG Repo Cleaner](https://rtyley.github.io/bfg-repo-cleaner/) for a simpler approach.
4. **Force-push** the cleaned history (coordinate with your team)

## Disable Secrets Checking

```sh
# Option A: delete the workflow
rm .github/workflows/ss-security-secrets-check.yml

# Option B: disable in GitHub UI → Actions → Secrets Detection → Disable workflow
```

## Running Locally

```sh
# Install Task (one-time)
curl -sL https://taskfile.dev/install.sh | sh -s -- -b /usr/local/bin

# Run secrets detection
task ss:security:secrets
```

Reports are saved to `.ss/reports/secrets/`.

[Security](https://slopstopper.dev/docs/security/index.html) · [API Headers & CORS](https://slopstopper.dev/docs/security/api-headers.html) · [CSP exceptions](https://slopstopper.dev/docs/security/csp-exceptions.html) · [Dynamic Application Security Testing (DAST)](https://slopstopper.dev/docs/security/dast.html) · [HTTPS Redirect and HSTS](https://slopstopper.dev/docs/security/https.html) · [Licence Inventory](https://slopstopper.dev/docs/security/licences.html) · [Static Application Security Testing (SAST)](https://slopstopper.dev/docs/security/sast.html) · [Secrets Detection](https://slopstopper.dev/docs/security/secrets.html) · [Dependency Vulnerability Scanning](https://slopstopper.dev/docs/security/vulnerability.html)
