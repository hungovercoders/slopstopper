# Project-shape profiles

📚 Docs · Architecture

[Docs](https://slopstopper.dev/docs.html) › [Architecture](https://slopstopper.dev/docs/architecture/index.html) › Project-shape profiles

A profile picks the checks that fit a repo's shape: `ui` for a website, `api` for a service with no pages, `library` for a package that serves nothing.

Each profile is a subset of the one around it: the browser checks need a served page, the API checks and the header scans need a URL, and the static checks need only the source.

![Diagram; its text follows.](https://slopstopper.dev/assets/docs/diagrams/fe30da530785-light.svg)

**The diagram as text**

```
flowchart TB
    subgraph UI["ui: a site, every check"]
        direction LR
        U1["smoke · E2E\nbroken links"]
        U2["accessibility\nCore Web Vitals"]
        U3["SEO · sitemap\nrobots · llms.txt"]
        subgraph API["api: endpoints, no pages"]
            direction LR
            A1["api-health\napi-latency"]
            A2["api-headers\nOpenAPI drift"]
            A3["CSP exceptions\nDAST via the spec"]
            subgraph LIB["library: nothing deployed"]
                direction LR
                L1["SAST · secrets"]
                L2["CVEs · licences"]
                L3["complexity · docs\nentry files · labels"]
            end
        end
    end
```

A **profile** is a named preset for `workflows.disabled`: it says which workflows a repo of that shape shouldn't carry. On an API the browser checks don't quietly no-op: they build, serve and audit nothing, and go red.

| Profile | Shape | Drops |
| --- | --- | --- |
| `ui` (default) | Serves HTML to a browser | Nothing while the repo has an API. With no API found, the four API checks are left out until one appears |
| `api` | JSON/gRPC endpoints, no pages | The ten browser checks. Keeps the API checks, CSP exceptions (APIs still set response headers) and DAST, via ZAP's OpenAPI mode |
| `library` | Library, CLI or package; nothing deployed | Everything that needs a URL |

**DAST scans an API through ZAP's OpenAPI mode.** The default scan is ZAP's *baseline*, which spiders a site from a root URL. That is right for an HTML surface and useless against a JSON API, which exposes no links to crawl. Setting `api.openapi.spec` switches the check to ZAP's API scan (`-f openapi`), which reads the spec and exercises the operations it declares. The scanned URL is passed as ZAP's `-O` host override, so a spec whose `servers` block names production can be run against a preview environment.

Until a spec is configured the check skips rather than scanning nothing, under the same "unconfigured is not failing" contract as the other API checks. The workflow branches the same way: with a spec it audits a resolved URL (`urls.preview` on PRs, `urls.production` on main), and without one it keeps the original path of building the repo and serving it on `localhost:8080`.

```sh
bash install.sh --profile api      # writes `profile: api` into .slopstopper.yml
slopstopper profile show           # what this repo resolves to, and why
slopstopper profile detect         # suggest one from the repo's contents
slopstopper profile list           # the full mapping
slopstopper profile disabled       # this repo's effective set, one per line (what install.sh and the Cloudflare trigger read)
slopstopper profile show --json    # any of these as JSON, for a script or an agent
```

## Design decisions

**The config is the home, not the flag.** `--profile` writes `profile:` into `.slopstopper.yml` and the installed workflow set is derived from that key on every run. The choice has to survive a re-run and be visible in review. That is the same reasoning as `workflows.disabled` itself, which exists so opting out isn't "delete the file and trust the marker".

**A preset over the existing mechanism, not new machinery.** A profile expands into the same disabled set that `workflows.disabled` already fed, resolved in one place ([`profiles.effective_disabled()`](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/profiles.py)):

```
effective = (profile.disables − workflows.enabled) ∪ workflows.disabled
```

So `slopstopper doctor` skipping a missing tool, `install.sh` deleting a workflow, and `slopstopper badges` (which globs what's on disk) all follow from the profile without knowing it exists. `workflows.enabled` is the escape hatch: an API that does serve a docs site can list `ss-reliability-broken-links-check.yml` and keep that one check. A profile only ever subtracts.

**One mapping, two readers.** The profile → workflow table lives in [`cli/slopstopper/data/profiles.json`](https://github.com/hungovercoders/slopstopper/blob/main/cli/slopstopper/data/profiles.json). The CLI reads it through `slopstopper.profiles`, and `slopstopper install` (what `install.sh` hands over to) resolves the workflow set through the same module, so there is no second copy of the mapping to drift.

**Detection suggests, never applies.** `slopstopper profile detect` sniffs for framework configs, HTML, OpenAPI specs and server-framework dependencies, and `install.sh` prints the suggestion when it differs from the active profile. It never writes the key: a curl-piped install is non-interactive, and a wrong silent pick (checks quietly off) is worse than the default superset (checks visibly red). When signals conflict, UI wins for the same reason.

**Profiles made `api` quiet before they made it covered.** Subtraction removes checks that don't apply; it doesn't add the ones that should. The API-shaped analogues were a separate increment, not a gap in the mechanism, and have all landed: smoke → [api-health](https://slopstopper.dev/docs/reliability/index.html#api-health-check), Core Web Vitals → [api-latency](https://slopstopper.dev/docs/reliability/index.html#api-latency-check), CSP exceptions → [api-headers](https://slopstopper.dev/docs/security/api-headers.html), docs-accuracy → [openapi](https://slopstopper.dev/docs/hygiene/index.html#openapi-drift), DAST's spider → [its OpenAPI scan mode](https://slopstopper.dev/docs/security/dast.html). Each is inert until configured. Under `ui` the four API checks ship only when the repo has an API: an OpenAPI/Swagger spec or proto file, a server-framework dependency, or an API check configured under `api.*` in `.slopstopper.yml` (`disables_without_api` in `cli/slopstopper/data/profiles.json`), so a static site doesn't run four jobs that check nothing and a UI with API routes still gets them without finding `workflows.enabled`. Re-run the installer after adding one to pick them up. Out of reach: detecting *undocumented* routes, which needs framework-specific route introspection.

[Architecture](https://slopstopper.dev/docs/architecture/index.html) · [PR feedback: one summary, compact detail](https://slopstopper.dev/docs/architecture/pr-feedback.html) · [Project-shape profiles](https://slopstopper.dev/docs/architecture/profiles.html) · [slopstopper-steward: the org-wide operator](https://slopstopper.dev/docs/architecture/steward.html)
