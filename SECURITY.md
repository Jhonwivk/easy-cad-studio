# Security Policy

## Scope & Execution Boundary
EasyCAD Studio is designed as a local single-user CAD workbench on macOS:
- All AI-generated modeling scripts (`model.py`) and deterministic geometry/DMU inspections execute inside `SandboxRunner` (`studio/geometry/runner.py`, `studio/worker.py`) using macOS `sandbox_init` isolation.
- Local API endpoints restrict `Origin` and require the `X-EasyCAD: 1` header on state-mutating requests.
- Project files and revisions are stored under user-local project storage outside the application source tree.

## Reporting a Vulnerability
If you discover a sandbox escape, path traversal, or other security vulnerability, please **do not** open a public issue with exploit details. Instead, report it privately via GitHub Security Advisories on this repository so it can be verified and patched responsibly.
