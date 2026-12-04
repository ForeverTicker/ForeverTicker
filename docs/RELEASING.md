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

```bash
git tag v0.1.0-alpha.59
git push origin v0.1.0-alpha.59
```

The workflow stamps the tag into `CompanionVersion` and the `.toc`, bakes in the
public key, builds, signs `SHA256SUMS.txt`, attests provenance, and publishes:
`ForeverTicker.exe`, `ForeverTicker-Addon.zip`, `SHA256SUMS.txt`, `SHA256SUMS.txt.sig`.
It refuses to publish if the secret key doesn't match the public variable.

Then, on the server, mirror the exe for companions older than this change
(they still self-update from foreverticker.com):

```bash
cd /path/to/foreverticker && venv/bin/python fetch_release.py
```

(or run it hourly from cron).

`build_companion.sh` has been removed: the server should never compile or
serve its own exe.
