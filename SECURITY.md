# Security Policy

## Trust & Verification
- All AddOn Lua files (`addon/Core.lua`, `addon/ForeverTicker.toc`) and the Windows companion source (`addon/ForeverTickerApp.cs`) are open for inspection in this repository.
- Official release binaries are built exclusively via `.github/workflows/release.yml` on GitHub-hosted `windows-latest` runners. Never run a `ForeverTicker.exe` from third-party re-uploads.
- Every GitHub Release includes `SHA256SUMS.txt` and a GitHub Artifact Attestation (SLSA build provenance) proving the binary was compiled directly from this repository.

## Network & Filesystem Boundaries
- `ForeverTicker.exe` only communicates over HTTPS with `foreverticker.com` (and `github.com` for release downloads).
- It only reads `SavedVariables\ForeverTicker.lua` and writes inside `Interface\AddOns\ForeverTicker` (plus its own directory during SHA-256-verified updates).

## Reporting a Security Issue
Please report security bugs privately via GitHub Security Advisories (`Security` tab -> `Report a vulnerability`) or email `security@foreverticker.com`.
