# Security controls and limitations

- Passwords use salted PBKDF2-HMAC-SHA256; tokens use HS256 and an environment secret. Registration grants the same standard permissions to every account. Project operations and approval decisions are checked against the authenticated project owner.
- Raw API keys are not stored in PostgreSQL or returned from settings endpoints. Provider HTTP exceptions avoid logging credential-bearing request details.
- Repository file paths reject traversal and sensitive dot-env/SSH key paths. Agent candidates have path and total-size limits. Repository inspection excludes environment files and dependency/VCS directories.
- Generated code runs only in Docker: network disabled, root filesystem read-only, no capabilities, no-new-privileges, non-root user, PID/memory/CPU limits, temporary writable filesystem, and forced cleanup. Docker daemon/socket access remains powerful host access and must be restricted to a trusted local operator.
- Approval is required for every generated code change; rejected changes are not applied. A snapshot is recorded before approved application.
- Healthcare endpoints require synthetic mode flags, synthetic labels, role/owner authorization, age validation, timezone-aware scheduling, unique active slots, and audit records. They are educational only.

Limitations: no refresh tokens, MFA, external identity integration, robust multi-process rate limiting, secret-manager integration, independent security audit, or verified container escape testing. The local API uses access tokens in browser storage. Docker/Compose, dependencies, external provider calls and connected database services must be verified before production-like use. Do not put real PHI or production secrets into this demonstration.
