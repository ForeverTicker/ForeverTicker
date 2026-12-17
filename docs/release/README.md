# Releasing ForeverTicker Floor

Nothing here is public until the last step, and that step is a person pressing Publish.

## Once
1. **Signing key** (done 2026-12-17, 4096-bit): the secret `UPDATE_SIGNING_KEY` holds the private key, the variable
   `UPDATE_PUBLIC_MODULUS` its public half (Settings > Secrets and variables > Actions). The maintainer keeps an
   offline copy; apps already out there only trust updates signed with it, so never replace it casually.
2. **CurseForge project** (by hand the first time): New project > WoW > Auction & Economy, paste `listing.md`,
   upload `ForeverTickerFloor-Addon.zip` from the release. Description: paste the rendered
   `curseforge-description.html` into the WYSIWYG editor. Automatic uploads (done): variables `CF_PROJECT_ID`
   (1882445) and `CF_GAME_VERSIONS` (game version names as CurseForge shows them, like `1.60.2`; update when
   Forever patches), secret `CF_API_TOKEN` (CurseForge > API tokens).
3. **Wago** (optional, by hand): same zip and text at addons.wago.io.

## Each release
1. `python -m pytest -q tests` passes; bump nothing by hand (the tag sets the version in the .toc and the app).
2. GitHub > Actions > the release workflow > **Run workflow**: branch `main` (the default), version like
   `2.3.0-beta.5` (or push a tag `v2.x.y` on main).
3. The workflow tests, builds and signs, and makes a **draft** release with the zip, the exe and the signed checksums.
4. Check the draft (download the exe, run it; unzip the addon into a test AddOns folder).
5. **Publish** the draft: not a pre-release, and set as the latest release (apps and the site only look at
   "latest"). Apps update themselves within 12 hours; CurseForge gets the zip automatically.

Each release also carries the app as `ForeverTicker.exe` (v1's name) in the signed list, so v1's "Check for
updates" swaps v1 for v2. v1's addon zip name is not shipped, so v1 never installs v2 addon files on its own.
