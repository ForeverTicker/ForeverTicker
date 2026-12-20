# Next release: 2.3.0-beta.8

Changes on `main` since beta.7, collected here for the release description. Clear this list after publishing.

- **Fixed:** an "AddOn 'ForeverTicker' tried to call the protected function 'ActionButton…:SetAttribute()'" error in combat, and the cooldown errors that followed it. Pressing or releasing Shift while your mouse was over an action bar button made ForeverTicker redraw that button's tooltip, which the game blocks in combat. ForeverTicker no longer redraws action bar or other protected buttons, and never redraws in combat; on those, the Shift lines show the next time you hover. Bag, AH and link tooltips still update the moment you press Shift.
