# Security Policy

## Trust & Verification
- The addon (`addon/ForeverTicker/`) and the Windows app's source (`app/ForeverTicker/`) are open for inspection in this repository.
- Official release binaries are built exclusively via `.github/workflows/release.yml` on GitHub-hosted runners, after the full test suite passes. Never run a `ForeverTickerFloor.exe` from third-party re-uploads. (Releases also carry the same app as `ForeverTicker.exe`, v1's old name, so v1's updater can move to it.)
- Every GitHub Release includes `SHA256SUMS.txt` and a GitHub Artifact Attestation (SLSA build provenance) proving the binary was compiled directly from this repository.

## Network & Filesystem Boundaries
- `ForeverTickerFloor.exe` only communicates over HTTPS with `foreverticker.com` (market data and opt-in crowd uploads) and GitHub (`api.github.com`, `github.com`, and GitHub's release download hosts) for updates.
- Program updates and addon code are downloaded **only** from GitHub Releases, and only installed if their SHA-256 appears in a `SHA256SUMS.txt` whose RSA signature matches the public key compiled into the exe. The signing key exists only as a GitHub Actions secret (plus the maintainer's offline backup), never on the server, so even a compromised foreverticker.com server cannot push code to your PC. See [docs/release/README.md](docs/release/README.md).
- It only reads `SavedVariables\ForeverTicker.lua` and writes inside `Interface\AddOns\ForeverTicker` and `Interface\AddOns\ForeverTicker_Data` (plus its own directory during verified updates).

## Reporting a Security Issue
Please report security bugs privately via GitHub: the repository's `Security` tab -> `Report a vulnerability`. Please don't open a public issue for security problems.
