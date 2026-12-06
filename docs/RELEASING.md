# Releasing ForeverTicker

Official builds are produced only by `.github/workflows/release.yml` on GitHub's
runners. The companion app updates itself (and the AddOn's `Core.lua` / `.toc`)
**only** from GitHub Releases, and only after verifying a signature on
`SHA256SUMS.txt` with a public key compiled into the exe. A compromised web
server can no longer push code to players.

## One-time setup: the update-signing key

Do this once, on a machine you trust (your Linux server is fine). Never commit
the private key or paste it anywhere except the GitHub secret.

```bash
# 1. Generate a 3072-bit RSA key
openssl genrsa -out update_signing_key.pem 3072

# 2. Print the public modulus (a long hex string after "Modulus=")
openssl rsa -in update_signing_key.pem -noout -modulus
```

3. In GitHub: **Settings → Secrets and variables → Actions**
   - **Secrets** tab → *New repository secret* → name `UPDATE_SIGNING_KEY`,
     value = the full contents of `update_signing_key.pem`
     (including the `-----BEGIN ... KEY-----` lines).
   - **Variables** tab → *New repository variable* → name `UPDATE_PUBLIC_MODULUS`,
     value = the hex string from step 2 (with or without the `Modulus=` prefix).
4. On the server, add the same modulus to `.env`:
   `UPDATE_PUBLIC_MODULUS=<hex>` (used by `fetch_release.py`).
5. Store `update_signing_key.pem` offline (password manager or USB drive),
   then delete it from the server: `shred -u update_signing_key.pem`.

If the private key is ever lost, generate a new pair and ship one release with
the new public key; players on older builds will need to download that one
release manually from GitHub.

## Cutting a release

Bump the committed version in the same PR as the change you are shipping, then
tag:

```bash
# addon/ForeverTicker.toc   ->  ## Version: 0.1.0-alpha.59
# addon/ForeverTickerApp.cs ->  CompanionVersion = "0.1.0-alpha.59"
git tag v0.1.0-alpha.59
git push origin v0.1.0-alpha.59
```

The workflow stamps the tag into `CompanionVersion` and the `.toc`, bakes in the
public key, builds, signs `SHA256SUMS.txt`, attests provenance, and publishes:
`ForeverTicker.exe`, `ForeverTicker-Addon.zip`, `SHA256SUMS.txt`, `SHA256SUMS.txt.sig`.
It refuses to publish if the secret key doesn't match the public variable.

**Why bump the committed value too.** The stamp only exists inside the release
build, so the committed version is what the *website* ships: `/api/addon/info`
reads the committed `.toc`, and so does the ZIP the site builds itself. Leave it
behind and the addon downloaded from foreverticker.com reports an older version
in-game than the companion does, which can misfire the addon's stale-version
warning. `tests/test_version_sync.py` keeps the two committed values equal to
each other, but it cannot know about a tag, so bump them by hand when tagging.

### Signing is optional during alpha

If `UPDATE_SIGNING_KEY` or `UPDATE_PUBLIC_MODULUS` is unset, the signing step
logs a warning, skips, and the release publishes **without**
`SHA256SUMS.txt.sig`; `fetch_release.py` then verifies the exe hash only. This
keeps alpha tags building before the key exists. Set both (see the one-time
setup above) to get signature enforcement back — that is required before any
public release.

Then, on the server, mirror the exe for companions older than this change
(they still self-update from foreverticker.com):

```bash
cd /path/to/foreverticker && venv/bin/python fetch_release.py
```

(or run it hourly from cron).

`build_companion.sh` has been removed: the server should never compile or
serve its own exe.
