# Next release: 2.3.0-beta.8

Changes on `main` since beta.7, collected here for the release description. Clear this list after publishing.

- **Fixed:** an "AddOn 'ForeverTicker' tried to call the protected function 'ActionButton…:SetAttribute()'" error in combat, and the cooldown errors that followed it. Pressing or releasing Shift while your mouse was over an action bar button made ForeverTicker redraw that button's tooltip, which the game blocks in combat. ForeverTicker no longer redraws action bar or other protected buttons, and never redraws in combat; on those, the Shift lines show the next time you hover. Bag, AH and link tooltips still update the moment you press Shift.
- The item you pick in the Prices search list is now highlighted, so you can see which one the details on the right belong to.
- **New: answers to guild price questions.** When a guildie asks what something costs ("how much is [Black Lotus]?", "pc arcanite bar", "?price Black Lotus"), ForeverTicker offers a ready answer in a small pop-up: the price, its time and the 7-day average. Nothing is sent unless you click **Reply in guild**. When one guildie's ForeverTicker answers, the others' pop-ups close, so the guild gets one answer. Never pops up in combat. Off by default: switch it on in `/ft` → Settings → "Offer to answer guild price questions".
