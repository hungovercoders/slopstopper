# API Headers & CORS

📚 Docs · Security

[Docs](https://slopstopper.dev/docs.html) › [Security](https://slopstopper.dev/docs/security/index.html) › API Headers & CORS

Audits a JSON API's response headers and CORS policy, where a permissive policy on a credentialed API is a cross-origin data leak. It is the API-shaped analogue of [CSP Exceptions](https://slopstopper.dev/docs/security/csp-exceptions.html): on an HTML surface, CSP is the header that decides what a document may load. On a JSON API there is no document to restrict, so CSP is largely irrelevant and **CORS** becomes the control that decides who may *read* the response. A permissive CORS policy on a credentialed API is a cross-origin data leak, not a style violation.

`security:api-headers` probes each endpoint in `api.headers.paths` and splits its findings into hard failures and advisory notes. A check that fails on advice becomes noise; one that only advises on a credentialed wildcard isn't doing its job.

## What it checks

| Finding | Hard fail? | Why |
| --- | --- | --- |
| `Access-Control-Allow-Origin: *` **with** `Access-Control-Allow-Credentials: true` | **always** | Browsers reject this pair, so the policy you intended was never actually enforced. It signals a misconfigured allowlist, not a working wildcard |
| `Access-Control-Allow-Origin: *` alone | unless `allow_wildcard_cors` | Correct for a genuinely public read-only API; a leak on anything else. Both wildcard rows are read from the plain response and from the answer to a request with an `Origin`, since most CORS middleware sends nothing until it sees one |
| `Access-Control-Allow-Origin: null` in answer to `Origin: null` | with credentials; advisory without | A sandboxed iframe or a `data:` document sends `Origin: null`, so allowing it allows any site |
| An arbitrary `Origin` reflected back, **with** credentials | yes | Any site can read authenticated responses. The check sends `https://slopstopper-cors-probe.invalid`, an [RFC 2606](https://www.rfc-editor.org/rfc/rfc2606) reserved TLD that can never resolve, and fails if it comes back allowed |
| An arbitrary `Origin` reflected back, without credentials | advisory | Leaks less, but an allowlist is still the right shape |
| A configured `allowed_origins` entry that is no longer allowed | yes | Catches an allowlist that silently stopped matching, such as a renamed frontend domain or a regex that no longer fires |
| `Vary: Origin` missing while the origin is echoed | advisory | A shared cache can serve one origin's allowance to another |
| `Strict-Transport-Security` missing, without a `max-age`, or `max-age=0` | on https, unless `require_hsts: false` | The same judgement as [`security:https`](https://slopstopper.dev/docs/security/https.html). Not asserted on http targets, where the header has no effect |
| `X-Content-Type-Options: nosniff` missing | unless `require_nosniff: false` | A JSON response a browser sniffs as HTML is an XSS vector |
| `X-Powered-By`, `X-AspNet-Version`, a versioned `Server` | advisory | Hands an attacker a version to look up; not the vulnerability itself |

## Configuration

```yaml
# .slopstopper.yml
api:
  base_path: ''                  # prefix the API is served under
  headers:
    paths: [/health, /v1/items]  # empty → the check skips gracefully (exit 0)
    require_hsts: true
    require_nosniff: true
    allow_wildcard_cors: false
    allowed_origins: [https://app.example.com]
```

With `api.headers.paths` empty the check exits 0 with a note. That is the same contract as [CSP exceptions](https://slopstopper.dev/docs/security/csp-exceptions.html) with `headers.source: null`. List the endpoints whose policy you care about, not every route.

## Running locally

```sh
task ss:security:api-headers -- https://api.example.com

# Override config from the command line
task ss:security:api-headers -- https://api.example.com \
  --path /health --path /v1/items --allowed-origin https://app.example.com

API_HEADERS_TEST_URL=https://api.example.com task ss:security:api-headers
```

Report: `.ss/reports/api-headers/api-headers-report.{md,json}`. Also part of the `task ss:security:scan` aggregate.

When no probed path answers at all, the check exits 2 and the report reads `DID NOT RUN`: an API that is not up yet is not a failed header contract. One endpoint that does not answer while others do is a failure, and is named.

**Caveat:** this probes a *live* origin. The CORS and HSTS headers usually come from your edge or proxy, which a local process often doesn't reproduce, so a clean local run is weaker evidence than a clean run against a deployed environment.

Env vars: `API_HEADERS_TEST_URL` (base URL), `API_HEADERS_PATHS` (comma-separated paths).

[Security](https://slopstopper.dev/docs/security/index.html) · [API Headers & CORS](https://slopstopper.dev/docs/security/api-headers.html) · [CSP exceptions](https://slopstopper.dev/docs/security/csp-exceptions.html) · [Dynamic Application Security Testing (DAST)](https://slopstopper.dev/docs/security/dast.html) · [HTTPS Redirect and HSTS](https://slopstopper.dev/docs/security/https.html) · [Licence Inventory](https://slopstopper.dev/docs/security/licences.html) · [Static Application Security Testing (SAST)](https://slopstopper.dev/docs/security/sast.html) · [Secrets Detection](https://slopstopper.dev/docs/security/secrets.html) · [Dependency Vulnerability Scanning](https://slopstopper.dev/docs/security/vulnerability.html)
