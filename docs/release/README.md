# Releasing ForeverTicker Floor

Nothing here is public until the last step, and that step is a person pressing Publish.

## Once
1. **Signing key.** v1's release workflow used the repository variable `UPDATE_PUBLIC_MODULUS` and the secret
   `UPDATE_SIGNING_KEY` (Settings > Secrets and variables > Actions). If both are still there, v2 uses them as they are.
   If not: make a 3072-bit RSA key on a machine you trust (`openssl genrsa -out ft-release.pem 3072`), put the PEM into
   the secret, and `openssl rsa -in ft-release.pem -noout -modulus` into the variable. Keep a copy of the PEM offline;
   apps already out there only trust updates signed with it.
2. **CurseForge project** (by hand the first time): New project > WoW > Auction & Economy, paste `listing.md`,
   upload `ForeverTickerFloor-Addon.zip` from the draft release. Then, for automatic uploads: variables
   `CF_PROJECT_ID` (the project ID) and `CF_GAME_VERSIONS` (WoW: Forever's game version ID, from
   https://wow.curseforge.com/api/game/versions with your token), secret `CF_API_TOKEN` (CurseForge > API tokens).
3. **Wago** (optional, by hand): same zip and text at addons.wago.io.

## Each release
1. `python -m pytest -q tests` passes; bump nothing by hand (the tag sets the version in the .toc and the app).
2. Tag the v2 branch: `git tag v2.3.0-beta.1 && git push origin v2.3.0-beta.1`.
3. The workflow tests, builds and signs, and makes a **draft** release with the zip, the exe and the signed checksums.
4. Check the draft (download the exe, run it; unzip the addon into a test AddOns folder).
5. **Publish** the draft. Apps then offer the update; CurseForge gets the zip if step 2 of "Once" is done.

The asset names (`ForeverTickerFloor.exe`, `ForeverTickerFloor-Addon.zip`) differ from v1's on purpose: v1 apps
never pick up v2 files. v1 users move by downloading the new app once.
