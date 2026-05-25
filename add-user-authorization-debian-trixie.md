Build a complete user authorization and account management system on server drug.rs under Debian 6.12.85-1 (2026-04-30) x86_64 GNU/Linux for and add it to already deployed Flutter web application of ai assistant. The system must be production-hardened against all common web vulnerabilities, perform server-side preflight readiness checks before every action, maintain comprehensive structured file logs for every action, and automatically detect, verify, and install all required software and package dependencies before any component is started or any action is executed.

---

## 000. Dependency Bootstrap System (runs first — before everything else)

The dependency bootstrap system must be the very first thing that executes when the project is set up or the server is started. It must verify that every required system-level tool, runtime, and package dependency is present at the correct version, and automatically install anything that is missing or out-of-date, before any application code runs.

This section defines the bootstrap runner, the full dependency manifest, per-platform install strategies, the verification protocol, rollback behaviour, and how results are logged and reported.

### Bootstrap runner

Implement a standalone bootstrap script that:
- Is executable independently: `./scripts/bootstrap.sh` (Linux/macOS) and `scripts\bootstrap.ps1` (Windows)
- Is also invoked automatically as the first step of the server start script and the CI/CD pipeline
- Runs all checks sequentially in dependency order (runtime → package manager → system services → app packages)
- Produces a human-readable summary table on completion:

  ┌─────────────────────────┬──────────┬─────────────┬────────────┐
  │ Dependency              │ Required │ Found       │ Status     │
  ├─────────────────────────┼──────────┼─────────────┼────────────┤
  │ Node.js                 │ ≥ 20.0.0 │ 20.11.0     │ OK         │
  │ Flutter SDK             │ ≥ 3.19.0 │ 3.19.3      │ OK         │
  │ Redis                   │ ≥ 7.0.0  │ not found   │ INSTALLED  │
  │ npm packages            │ see lock  │ —           │ INSTALLED  │
  └─────────────────────────┴──────────┴─────────────┴────────────┘

- Exit with code 0 only when all required dependencies are satisfied
- Exit with code 1 and a clear error list if any required dependency could not be installed or verified
- Write a bootstrap log entry to logs/bootstrap.log (created if absent) in the same structured JSON format as Section 00

### Bootstrap log file

In addition to the log files defined in Section 00, produce:

  logs/bootstrap.log  — one JSON entry per dependency check/install attempt

Entry format:
  {
    "ts": "...",
    "level": "INFO|WARN|ERROR",
    "category": "bootstrap",
    "dependency": "redis",
    "action": "check|install|verify|skip",
    "required_version": ">=7.0.0",
    "found_version": "not_found",
    "outcome": "installed|already_ok|upgraded|failed|skipped",
    "install_method": "apt|brew|winget|npm|pip|pub|manual",
    "duration_ms": 4210,
    "detail": { ... }
  }

---

### Dependency manifest

#### A. System runtimes

These must be present on the host OS. If missing, the bootstrap script installs them using the platform package manager.

Node.js
  Required version: ≥ 20.0.0 (LTS)
  Check: node --version
  Install (Linux/Debian): curl -fsSL https://deb.nodesource.com/setup_20.x | sudo bash - && sudo apt-get install -y nodejs
  Install (macOS): brew install node@20
  Install (Windows): winget install OpenJS.NodeJS.LTS
  Post-install verify: node --version, npm --version

Flutter SDK
  Required version: ≥ 3.19.0
  Check: flutter --version
  Install (Linux/macOS): use Flutter Version Manager (fvm); fvm install 3.19.3 && fvm global 3.19.3
  Install (Windows): winget install Google.Flutter or download from flutter.dev
  Post-install verify: flutter doctor -v (must show no blocking issues for web target); flutter config --enable-web
  Note: if flutter doctor reports missing Chrome or web tooling, install them and re-run verify

Dart SDK
  Required version: ≥ 3.3.0 (bundled with Flutter; verify separately)
  Check: dart --version
  Note: always installed with Flutter; verify version matches Flutter channel requirements

Backend runtime (choose one based on project stack; bootstrap detects which is in use):
  Node.js (if backend is Express/Fastify/NestJS): already covered above
  Python ≥ 3.11 (if backend is FastAPI/Django): check python3 --version; install via deadsnakes PPA (Linux), brew (macOS), winget (Windows)
  Go ≥ 1.22 (if backend is Go): check go version; install via official tarball or package manager
  Java ≥ 21 / JVM (if backend is Spring Boot): check java -version; install via SDKMAN or package manager

Git
  Required version: ≥ 2.40.0
  Check: git --version
  Install: sudo apt-get install git / brew install git / winget install Git.Git

curl and wget
  Required: both present (used by install scripts)
  Install if missing: sudo apt-get install curl wget

unzip and tar
  Required: both present (used for SDK extraction)
  Install if missing: sudo apt-get install unzip tar

#### B. Package managers

npm
  Required version: ≥ 10.0.0
  Check: npm --version
  Upgrade if outdated: npm install -g npm@latest

pub (Dart/Flutter package manager)
  Bundled with Flutter; verify: flutter pub --version

pip / pip3 (if Python backend)
  Required: present and pointing to Python 3.11+
  Check: pip3 --version
  Upgrade: pip3 install --upgrade pip

#### C. System services and infrastructure

Redis
  Required version: ≥ 7.0.0
  Purpose: session store, rate limiter backend, OAuth state/PKCE storage
  Check: redis-server --version; redis-cli ping (must return PONG)
  Install (Linux/Debian): sudo apt-get install redis-server && sudo systemctl enable redis-server && sudo systemctl start redis-server
  Install (macOS): brew install redis && brew services start redis
  Install (Windows): winget install Redis.Redis or use WSL2 with Linux install
  Post-install verify: redis-cli ping returns PONG; redis-cli info server shows version ≥ 7.0.0
  Configuration check: verify maxmemory-policy is set (warn if not); verify requirepass is set in production (warn if not in production environment)

PostgreSQL (or chosen relational database)
  Required version: ≥ 15.0 (or equivalent for chosen DB)
  Check: psql --version; pg_isready -h localhost
  Install (Linux/Debian): sudo apt-get install postgresql-15 && sudo systemctl enable postgresql && sudo systemctl start postgresql
  Install (macOS): brew install postgresql@15 && brew services start postgresql@15
  Install (Windows): winget install PostgreSQL.PostgreSQL
  Post-install verify: pg_isready returns "accepting connections"; psql -c "SELECT version();" succeeds
  Configuration check: verify DATABASE_URL env var is set; verify connection with a test query; verify SSL mode in production

  If Firebase is chosen instead of PostgreSQL:
    Check: firebase --version (Firebase CLI)
    Install: npm install -g firebase-tools
    Verify: firebase login --no-localhost (CI) or firebase login (interactive); firebase projects:list succeeds

OpenSSL
  Required version: ≥ 3.0.0
  Purpose: TLS certificate generation for local dev, JWT key generation
  Check: openssl version
  Install (Linux): sudo apt-get install openssl
  Install (macOS): brew install openssl@3
  Install (Windows): winget install ShiningLight.OpenSSL

#### D. Build and development tools

Chrome / Chromium
  Required: present (Flutter web requires Chrome for debug and testing)
  Check: google-chrome --version or chromium --version
  Install (Linux): sudo apt-get install chromium-browser
  Install (macOS): brew install --cask google-chrome
  Install (Windows): winget install Google.Chrome
  Post-install: set CHROME_EXECUTABLE env var if not on PATH

Docker (optional but recommended for local service isolation)
  Check: docker --version; docker compose version
  If absent: log WARN (not ERROR); suggest installation; do not block startup
  If present: verify Docker daemon is running (docker info succeeds)

#### E. Backend Node.js packages (npm)

Run npm ci (not npm install) to install from package-lock.json exactly.
If package-lock.json is absent: run npm install and generate it; log WARN.
After install, run npm audit --audit-level=high; fail bootstrap if high or critical CVEs found (log full audit output to bootstrap.log).

Required packages (non-exhaustive; generate package.json with at minimum):

  Runtime dependencies:
    express / fastify / @nestjs/core    — HTTP server framework
    jsonwebtoken                         — JWT issuance and verification
    bcrypt                               — password hashing (bcrypt, cost factor ≥ 12)
    uuid                                 — UUID v4 generation
    ioredis / redis                      — Redis client
    nodemailer / @sendgrid/mail / resend — transactional email
    passport (+ strategy packages)      — OAuth strategy orchestration
    openid-client                        — OIDC / OAuth 2.0 PKCE client
    samlify or node-saml                 — SAML 2.0 SP implementation
    helmet                               — security HTTP headers
    express-rate-limit / @fastify/rate-limit — rate limiting middleware
    cors                                 — CORS middleware
    zod / joi / ajv                      — request schema validation
    winston / pino                       — structured logging
    winston-daily-rotate-file            — log rotation
    dotenv                               — env var loading
    axios / node-fetch                   — HTTP client (for HIBP, JWKS fetches)
    node-cron                            — scheduled tasks (token cleanup, log rotation)

  Dev / test dependencies:
    jest / vitest                        — unit and integration testing
    supertest                            — HTTP integration testing
    @types/* packages                    — TypeScript type definitions (if TypeScript)
    typescript                           — TypeScript compiler (if TypeScript)
    eslint + security plugins            — static analysis
    owasp-dependency-check               — CVE scanning (run via npm script)

  Version pinning: all versions pinned in package-lock.json; no floating ^ or ~ in production dependencies in package.json.

#### F. Flutter / Dart packages (pub)

Run flutter pub get after verifying pubspec.lock is present.
If pubspec.lock is absent: run flutter pub get and generate it; log WARN.
After install, run flutter pub outdated; log WARN for any outdated packages; log ERROR and fail for any package with a known security advisory.

Required Flutter packages (non-exhaustive; add to pubspec.yaml):

  flutter_appauth          — OAuth / OIDC Authorization Code + PKCE flow
  flutter_secure_storage   — secure local credential storage (token cache only)
  http / dio               — HTTP client
  flutter_riverpod / riverpod — state management (preferred) or flutter_bloc
  go_router                — deep-link aware routing with redirect guards
  google_sign_in           — Google Sign-In SDK (web-compatible)
  sign_in_with_apple       — Apple Sign In (web-compatible wrapper)
  cached_network_image     — image caching
  flutter_svg              — SVG provider button icons
  intl                     — internationalisation and date formatting
  logging                  — Dart structured logging (forwards to backend log endpoint)
  package_info_plus        — app version detection
  url_launcher             — open external links (email clients, OAuth popups)
  uuid                     — UUID v4 generation client-side

  Dev dependencies:
    flutter_test            — Flutter testing framework
    mockito / mocktail      — mocking
    integration_test        — Flutter integration testing
    very_good_analysis      — strict lint rules

#### G. System environment and PATH verification

After all installs, verify PATH contains all required binaries:
  flutter, dart, node, npm, git, redis-server, redis-cli, psql (or firebase), openssl, curl, wget, unzip

For each binary:
  - Record resolved path (which flutter / where flutter)
  - Record version string
  - Confirm it matches required version range
  - Log result to bootstrap.log

---

### Install strategies by OS

Detect OS at bootstrap start:
  Linux: read /etc/os-release; support Debian/Ubuntu (apt), Fedora/RHEL (dnf/yum), Arch (pacman)
  macOS: check for Homebrew (brew --version); if absent, install Homebrew first (fetch installer from brew.sh); then use brew for all installs
  Windows: check for winget (winget --version); if absent, log ERROR with manual install instructions for winget; use winget for system packages; use npm/pip/pub for language packages
  Docker / CI: detect CI environment (CI=true env var); use non-interactive install flags everywhere (-y, --yes, --non-interactive); skip browser installs if DISPLAY is not set

For each install attempt:
  1. Check if already installed at required version → skip if satisfied (log INFO: already_ok)
  2. Check if installed but outdated → upgrade using the same install method (log INFO: upgraded)
  3. If not installed → install (log INFO: installed)
  4. After install: re-run the version check → if still failing, log ERROR and mark dependency as FAILED
  5. If FAILED and dependency is required: halt bootstrap with exit code 1 and print manual install instructions
  6. If FAILED and dependency is optional: log WARN, continue, disable the feature that requires it

---

### Rollback and failure handling

- Before upgrading any existing installation, record the current version to bootstrap.log
- If an upgrade fails: attempt to restore the previous version; log the rollback attempt and outcome
- If rollback also fails: log ERROR with manual recovery instructions; exit code 1
- Never leave a dependency in a partially-installed state without logging it
- On any hard failure: print a BOOTSTRAP FAILED summary listing every failed dependency with the exact error message and a suggested manual fix command

---

### Re-run policy and caching

- On subsequent runs, skip checks that passed within the last 24 hours (record pass timestamp in .bootstrap-cache.json at project root)
- Force full re-check: ./scripts/bootstrap.sh --force
- Always force full re-check in CI (detect via CI env var; ignore cache)
- Invalidate cache automatically if package-lock.json or pubspec.lock modification time is newer than cache timestamp

---

### Bootstrap integration with server start

The server start script (e.g. npm run start, npm run dev, or equivalent) must:
1. Call the bootstrap runner first: node scripts/bootstrap.js (or ./scripts/bootstrap.sh)
2. If bootstrap exits with code 1: abort server start; print "Startup aborted: dependency bootstrap failed. See logs/bootstrap.log for details."
3. If bootstrap exits with code 0: proceed with environment_config check (Section 0), then preflight checks (Section 0), then start the HTTP server
4. Log a system_event server_start entry to app.log only after bootstrap, config check, and preflight all pass

---

### CI/CD integration

In the CI pipeline (GitHub Actions / GitLab CI / Jenkins / equivalent), add a bootstrap job as the first job:

  bootstrap:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: Run dependency bootstrap
        run: ./scripts/bootstrap.sh --ci
      - name: Upload bootstrap log
        uses: actions/upload-artifact@v4
        with:
          name: bootstrap-log
          path: logs/bootstrap.log

All subsequent jobs (test, build, deploy) depend on the bootstrap job completing successfully.

---

## 0. Server Preflight Readiness System (runs after bootstrap)

Before executing any user-facing action, the server performs a preflight check verifying every required dependency is healthy.

preflightCheck(action: ActionType): PreflightResult

PreflightResult { ready: boolean; failedChecks: CheckResult[]; warnings: CheckResult[] }
CheckResult { name: string; status: "ok"|"fail"|"warn"; message: string; latencyMs: number }

- Run all checks in parallel; cache with 5-second TTL
- Circuit breaker per dependency: open after 5 consecutive failures
- Expose GET /health and GET /health/detail (auth-protected)
- Preflight failure → HTTP 503 { "error": "service_unavailable", "retryAfter": N }
- All failures trigger ops alert

Per-action preflight checks:
  database_write: write probe; pool < 90% — registration, login session, magic link, password reset, account changes, chat save, newsletter, OAuth/SSO account creation
  database_read: read probe — login lookup, token validation, chat fetch, account read, provider link status
  email_service: no-op API status + SPF/DKIM/DMARC DNS check — all email-sending actions
  token_signing_key: key loaded, min length, rotation deadline warn — all JWT issuance
  oauth_provider_reachability (lazy per provider): JWKS + token endpoint + credentials + redirect URI — OAuth login/register/link
  saml_idp_metadata (SSO): metadata parseable, certs not expired — SSO actions
  captcha_service: API reachable or local render functional — registration, login escalation
  hibp_api: reachable, latency < 2000ms, fail-open — registration, password reset
  session_store: Redis PING, memory > 20% — magic link, OAuth state, login session
  rate_limiter: responsive, fail-closed on outage — all auth endpoints
  storage_service: bucket accessible — profile image upload
  environment_config: startup-only, refuses start on missing required vars

---

## 00. File Logging System (runs after bootstrap, before any action)

Five log files in LOG_DIR: app.log (INFO/WARN/ERROR), audit.log (AUDIT, immutable), debug.log (DEBUG when enabled), preflight.log (all preflight results), error.log (ERROR duplicated for triage). Plus bootstrap.log from Section 000.

All entries: single-line JSON, fields: ts, level, category, action, outcome, request_id, user_id, session_id, ip, user_agent, method, path, duration_ms, detail.
Never log: passwords, raw tokens, CAPTCHA answers, cookie values, secret/key/private values → [REDACTED].
AUDIT entries written synchronously before HTTP response.
Rotation: at LOG_MAX_FILE_SIZE_MB; compress to .gz; retain LOG_MAX_FILES_RETAINED files.
Flush interval ≤ 1 second; flush on SIGTERM/SIGINT.
Unwritable log dir → refuse to start.

Action catalogue: user_register_email, user_register_oauth, user_login_password, user_login_magic_link_request, user_login_magic_link_redeem, user_login_oauth_initiate, user_login_oauth_callback, user_login_sso_initiate, user_login_sso_callback, user_logout, user_token_refresh, email_confirmation_send, email_confirmation_verify, password_reset_request, password_reset_complete, account_name_change, account_email_change_request, account_email_change_confirm, account_password_change, account_delete_request, account_delete_confirm_hard, account_delete_cancel, oauth_provider_link, oauth_provider_unlink, chat_session_create, chat_message_save, chat_session_fetch, chat_session_delete, chat_search, newsletter_subscribe, newsletter_unsubscribe, preflight_check_result, security_event, system_event.

Each action has defined: log level per outcome, outcome values (success/failure/denied/warn/error), and a structured detail payload. security_event covers: brute_force_threshold_reached, token_reuse_detected, idor_attempt, oauth_state_mismatch, saml_xxe_attempt, saml_replay_detected, captcha_replay_attempt, csrf_token_invalid, rate_limit_exceeded, jwt_alg_none_attempt, redirect_uri_manipulation.

Debug CLI / admin API: GET /admin/logs/search — filter by level/category/action/outcome/user_id/ip/request_id/date range; reads .gz files; read-only.

---

## 1. Registration — Email & Password

Bootstrap dependencies: Node.js, npm packages (bcrypt, zod, nodemailer/resend, winston), Redis, PostgreSQL/Firebase, OpenSSL
Preflight checks: database_write, email_service, captcha_service, hibp_api, token_signing_key, rate_limiter
Log actions: user_register_email, email_confirmation_send, security_event (captcha_replay_attempt)

- Full name, email, password, image CAPTCHA (visual math, server-generated, session-bound)
- Client-side + server-side validation; HIBP k-anonymity check; confirmation email on success

Security: SQL injection prevention, XSS escaping + CSP, mass assignment whitelist, email enumeration prevention, CAPTCHA server-side bind, weak password check, open redirect allowlist, constant-time comparisons

---

## 2. Registration & Login — OAuth / Social Providers

Bootstrap dependencies: npm packages (openid-client, passport, samlify/node-saml), Flutter packages (flutter_appauth, google_sign_in, sign_in_with_apple)
Preflight checks: database_write, database_read, oauth_provider_reachability (per provider), token_signing_key, session_store, rate_limiter; + saml_idp_metadata for SSO
Log actions: user_register_oauth, user_login_oauth_initiate, user_login_oauth_callback, user_login_sso_initiate, user_login_sso_callback, security_event (oauth_state_mismatch, saml_xxe_attempt, saml_replay_detected, redirect_uri_manipulation, jwt_alg_none_attempt)

Providers: Google, Apple, Microsoft, GitHub, Facebook, Twitter/X, Yandex, SSO (SAML 2.0 + OIDC)
All: Authorization Code + PKCE server-side; validate id_token via JWKS; store provider sub; never store OAuth tokens beyond exchange.
Apple: name on first response only; validate aud/iss/exp.
SSO: SAML 2.0 + OIDC; tenant-level IdP config; JIT provisioning; attribute mapping; IdP-initiated with RelayState validation.

UX: brand-compliant buttons; auto-create on first OAuth login; link prompt on email match; email prompt if no email from provider; link/unlink in settings with safety check.

Security: CSRF state, PKCE S256, redirect_uri allowlist, aud/iss/nonce validation, JWKS caching + kid rotation, XXE-disabled SAML parsing, SSO replay prevention, HttpOnly cookie state storage, minimum scopes.

---

## 3. Email Confirmation

Bootstrap dependencies: email service package, Redis, PostgreSQL/Firebase
Preflight checks: database_read, database_write, email_service, rate_limiter
Log actions: email_confirmation_send, email_confirmation_verify, security_event (brute_force_threshold_reached)

Security: CSPRNG token (32 bytes), hashed storage, single-use invalidation, rate-limited verification, CSRF on confirmation endpoint, HTTPS + HSTS links

---

## 4. Login — Password

Bootstrap dependencies: bcrypt, jsonwebtoken, ioredis, express-rate-limit
Preflight checks: database_read, database_write, token_signing_key, session_store, rate_limiter
Log actions: user_login_password, security_event (brute_force_threshold_reached, rate_limit_exceeded)

Security: breach DB check, exponential back-off + lockout per account and IP, identical error timing, session fixation prevention, clickjacking headers, secure cookies, HSTS preload, CSRF synchroniser token

---

## 5. Login — Magic Link

Bootstrap dependencies: crypto (built-in), email service package, ioredis, jsonwebtoken
Preflight checks: database_write, email_service, token_signing_key, session_store, rate_limiter
Log actions: user_login_magic_link_request, user_login_magic_link_redeem, security_event (rate_limit_exceeded)

Security: SHA-256 hashed token, 256-bit CSPRNG, IP+UA binding, enumeration-safe response, atomic mark-used, no-referrer policy, redirect allowlist, phishing-resistant email content

---

## 6. Forgot / Reset Password

Bootstrap dependencies: crypto, email service, bcrypt, ioredis
Preflight checks: database_read, database_write, email_service, hibp_api, token_signing_key, rate_limiter
Log actions: password_reset_request, password_reset_complete, security_event (brute_force_threshold_reached)

Security: single-use token, enumeration-safe response, no user ID in token, full session revocation, concurrent reset token invalidation, HIBP check on new password

---

## 7. Account Settings

Bootstrap dependencies: bcrypt, jsonwebtoken, email service, ioredis, oauth packages
Preflight checks: database_read, database_write, email_service (email change), token_signing_key, rate_limiter, oauth_provider_reachability (link/unlink)
Log actions: account_name_change, account_email_change_request, account_email_change_confirm, account_password_change, account_delete_request, account_delete_confirm_hard, account_delete_cancel, oauth_provider_link, oauth_provider_unlink, security_event (idor_attempt, csrf_token_invalid)

Security: server-side IDOR scoping, re-auth before sensitive changes, CSRF on all mutations, no email enumeration on change, session invalidation on email change, soft-delete with 30-day grace, HTML-escaped profile fields, OAuth unlink safety check

---

## 8. AI Chat History

Bootstrap dependencies: PostgreSQL/Firebase, ioredis (rate limiter)
Preflight checks: database_read, database_write, rate_limiter
Log actions: chat_session_create, chat_message_save, chat_session_fetch, chat_session_delete, chat_search, security_event (idor_attempt)

Security: UUID v4 session IDs, XSS sanitisation + CSP, parameterised search, cross-user isolation tests, metadata-only list endpoint, bulk-delete CSRF + confirmation

---

## 9. Newsletter Subscription

Bootstrap dependencies: email service package, PostgreSQL/Firebase
Preflight checks: database_read, database_write, email_service, rate_limiter
Log actions: newsletter_subscribe, newsletter_unsubscribe, security_event (csrf_token_invalid)

Security: CSRF token on state changes, signed expiring unsubscribe tokens, enumeration-safe response, app-owned domain links

---

## 10. Global Security Requirements

Input validation: server-side schema validation (zod/joi/ajv); reject unknown fields; max lengths; return 400.
Auth: JWT 15-min access + 7-day refresh with rotation and reuse detection (family revocation).
Transport: HTTPS + HSTS preload; CSP, X-Content-Type-Options, X-Frame-Options, Referrer-Policy, Permissions-Policy.
CORS: allowlist only; reject credentialed requests from unlisted origins.
Supply chain: npm audit + flutter pub outdated in CI; block on high/critical CVEs; Snyk or OWASP Dependency-Check; no stack traces in API errors.
Logging: as Section 00; AUDIT written synchronously; X-Request-ID in all responses.
Rate limiting: sliding-window at gateway; 429 + Retry-After; CAPTCHA escalation after 3 failures.
Error handling: generic client messages; full detail in logs; consistent response shapes; 503 + retryAfter on preflight failure.
Security testing: OWASP Top 10 acceptance criteria; ZAP/Burp in CI; unit tests covering all security controls + bootstrap logic + log redaction; pentest of OAuth flows; manual redirect/callback review.

---

## Technical Requirements

- Flutter web (no mobile-specific APIs)
- State management: Riverpod (preferred) or BLoC
- Backend: RESTful API or Firebase; all OAuth server-side
- Auth: JWT + refresh rotation; HttpOnly cookies preferred over localStorage
- OAuth: flutter_appauth, googleapis_auth, openid-client; no custom OAuth implementation
- Emails: SendGrid, Resend, or Firebase Extensions
- Logging: Winston + winston-daily-rotate-file (Node.js) or equivalent; NDJSON to files as Section 00
- Preflight: composable middleware; each check independently testable and mockable
- Bootstrap: standalone script executable before server start and in CI; logs to bootstrap.log; halts on missing required dependencies
- Graceful error states; loading indicators; skeleton screens; user-safe messages for all failures

---

## UX Requirements

- Official brand-compliant OAuth provider buttons
- Smooth transitions between auth screens
- Success / error snackbars for all actions
- "Service temporarily unavailable, please try again in N seconds" on 503
- Deep-link preservation after login and OAuth callbacks
- Auto-logout on token expiry with session-expired notification
- Mobile-responsive layout (min width 320px)
- Account Settings: connected providers, link date, unlink with safety check