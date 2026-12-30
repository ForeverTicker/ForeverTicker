# Next release: 2.3.0-beta.12

Changes on `main` since beta.11, collected here for the release description. Clear this list after publishing.

- **Fixed: soulbound items counted at AH prices.** A bind-on-equip item you've worn can't be sold on the AH, so your bag value on Home now counts it at vendor price (or its disenchant value, if you're an enchanter and disenchanting is a near-sure win). The bar no longer suggests posting soulbound items, and the Disenchant page never says "Sell on AH" for them.
- **New: disenchants know about the Arcane Salvager.** Each disenchant you share now says whether a Salvager was in use: one you placed, one a groupmate placed (their ForeverTicker tells yours), or one anyone nearby placed (from the combat log, read only out of combat). That lets ForeverTicker measure WoW: Forever's real disenchant odds and the Salvager's real bonus separately. `/ft salvager` shows whether yours count as with it right now.
- Disenchant values now learn from players' real WoW: Forever results, including Forever's own materials such as Malleable Essence from the new raid's items (shown once enough results are shared).
