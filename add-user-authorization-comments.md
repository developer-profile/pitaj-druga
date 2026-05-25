A new Section 0 — Server Preflight Readiness System — is now the foundation of the entire prompt. Here's what it introduces:

A reusable preflight middleware that runs before every action and returns a structured `PreflightResult` with named `CheckResult` items — ready, failed, or warning — so failures are always explicit and auditable rather than silent mid-operation crashes.

9 named checks, each independently testable:

- `database_write` / `database_read` — lightweight probe queries with connection pool utilisation check
- `email_service` — no-op API status call (not a real email); also verifies SPF/DKIM/DMARC DNS records on startup
- `token_signing_key` — verifies key is loaded, meets minimum length, and is not near rotation deadline
- `oauth_provider_reachability` — runs lazily per provider: JWKS reachable, token endpoint up, credentials present, redirect URI matches allowlist
- `saml_idp_metadata` — IdP metadata parseable, SP and IdP certificates not expired
- `captcha_service` — external API reachable or local image generation functional
- `hibp_api` — HIBP reachable with latency check; fail-open with audit log entry if unavailable (doesn't block registration)
- `session_store` — Redis PING with memory headroom check
- `rate_limiter` — fail-closed if unavailable (auth endpoints deny all requests during outage)
- `environment_config` — checked at startup; lists every required env var; refuses to start if any are missing; disables features gracefully for optional missing vars

Each of sections 1–9 now starts with a `Preflight checks required:` line listing exactly which checks must pass before that action runs. The system runs all checks in parallel, caches results for 5 seconds to handle burst traffic, uses a circuit breaker per dependency (open after 5 consecutive failures), and maps all errors to a safe `service_unavailable` + `retryAfter` response — no internal dependency names ever reach the client.

---

Section 00 — File Logging System is now a full standalone specification. Here's what it introduces:
5 dedicated log files, each with a clear purpose — app.log for general operations, audit.log for immutable security records, debug.log for trace-level detail, preflight.log for all dependency checks, and error.log as a fast-triage duplicate of errors. All rotate at a configurable size limit, compress to .gz, and retain a configurable number of files.
A complete action catalogue — every user and system action is named in snake_case with its log level, all possible outcome values, and an exact detail payload schema. This covers 30+ distinct actions across auth, account, chat, newsletter, preflight, security, and system categories. Security anomalies like IDOR attempts, SAML replay, OAuth state mismatch, CSRF failures, and alg:none JWT attacks each get their own security_event entry with structured fields.
Hard redaction rules — a named list of fields that must never appear in any log under any circumstances: raw passwords, tokens, magic links, OAuth tokens, CAPTCHA answers, cookie values. Any would-be sensitive value is replaced with [REDACTED].
Durability guarantees — AUDIT entries are written synchronously before the HTTP response is sent. If the log directory is unwritable at startup the server refuses to start. Disk write failures fall back to stderr and trigger an ops alert.
A debug CLI tool is specified — read-only, reads .gz rotated files transparently, supports filtering by level/action/outcome/user/IP/request_id/date range, and outputs pretty JSON, table, or raw NDJSON.
Each of sections 1–9 now also lists the exact log actions that must be emitted for that feature, so the AI assistant knows which log entries to wire up per endpoint.

---

Section 000 — Dependency Bootstrap System is now the very first thing that runs, before preflight checks and before the server starts. Here's what it covers:
Two bootstrap scripts — ./scripts/bootstrap.sh for Linux/macOS and scripts\bootstrap.ps1 for Windows — both callable standalone and invoked automatically on every server start and CI run.
A full dependency manifest across 7 categories:

System runtimes — Node.js ≥ 20, Flutter SDK ≥ 3.19, Dart ≥ 3.3, backend runtime (Node/Python/Go/Java auto-detected), Git, curl, wget, unzip, tar
Package managers — npm ≥ 10, pub (bundled with Flutter), pip3
System services — Redis ≥ 7.0 with PING verify and config checks (maxmemory-policy, requirepass), PostgreSQL ≥ 15 with pg_isready verify, or Firebase CLI as alternative, OpenSSL ≥ 3.0
Build tools — Chrome/Chromium for Flutter web, Docker (optional, warn if absent)
npm packages — full list covering the entire auth stack (jsonwebtoken, bcrypt, openid-client, samlify, helmet, winston, zod, ioredis, and more) installed via npm ci with npm audit blocking on high/critical CVEs
Flutter/Dart packages — full pubspec list (flutter_appauth, go_router, flutter_riverpod, sign_in_with_apple, etc.) installed via flutter pub get with outdated/advisory checks
PATH verification — every required binary checked for resolved path and version after install

Per-OS install strategies — apt for Debian/Ubuntu, dnf for Fedora/RHEL, pacman for Arch, brew for macOS (auto-installing Homebrew if absent), winget for Windows, with non-interactive flags auto-enabled in CI.
Smart re-run caching — results cached in .bootstrap-cache.json for 24 hours, skipped on unchanged lockfiles, always force-run in CI (CI=true).
Rollback on upgrade failure — records the previous version before upgrading; attempts to restore it if the upgrade fails; logs every step.
A dedicated bootstrap.log file in the same structured JSON format as the rest of the logging system, with one entry per dependency check/install attempt.
Each of sections 1–9 now also lists Bootstrap dependencies: — the specific packages that must be confirmed installed before that feature's code is allowed to run.