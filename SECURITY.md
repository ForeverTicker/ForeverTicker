# Security Policy

## Trust & Verification
- All AddOn Lua files (`addon/Core.lua`, `addon/ForeverTicker.toc`) and the Windows companion source (`addon/ForeverTickerApp.cs`) are open for inspection in this repository.
- Official release binaries are built exclusively via `.github/workflows/release.yml` on GitHub-hosted `windows-latest` runners. Never run a `ForeverTicker.exe` from third-party re-uploads.
- Every GitHub Release includes `SHA256SUMS.txt` and a GitHub Artifact Attestation (SLSA build provenance) proving the binary was compiled directly from this repository.

## Network & Filesystem Boundaries
- `ForeverTicker.exe` only communicates over HTTPS with `foreverticker.com` (market data and opt-in crowd uploads) and GitHub (`api.github.com`, `github.com`, and GitHub's release download hosts) for updates.
- Program updates and AddOn code (`Core.lua`, `ForeverTicker.toc`) are downloaded **only** from GitHub Releases, and only installed if their SHA-256 appears in a `SHA256SUMS.txt` whose RSA signature matches the public key compiled into the exe. The signing key exists only as a GitHub Actions secret, so even a compromised foreverticker.com server cannot push code to your PC. See [docs/RELEASING.md](docs/RELEASING.md).
- It only reads `SavedVariables\ForeverTicker.lua` and writes inside `Interface\AddOns\ForeverTicker` (plus its own directory during verified updates).

## Reporting a Security Issue
Please report security bugs privately via GitHub Security Advisories (`Security` tab -> `Report a vulnerability`) or email `security@foreverticker.com`.
