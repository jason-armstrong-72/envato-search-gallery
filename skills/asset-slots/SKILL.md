---
name: asset-slots
description: Try Envato stock images in place on a page under construction, cycle candidates, set the crop, lock one, accept it (opens Envato), and later swap in the licensed download. Use for "try stock photos in the real layout", "asset slots", "put placeholder Envato images on the site", or "swap in the images I downloaded". Needs the Envato MCP server for searching.
---

# Asset slots

A slot is a named place on a page that wants a stock image. The dev overlay shows watermarked Envato
previews there so the layout can be judged with real pictures, the person picks and crops, and after
they license and download the files, `swap` puts them in and the build lets the site ship.

Rules that come from Envato's terms, and do not bend:

- Previews are for choosing only. They are hotlinked from `*.envatousercontent.com` with
  `referrerpolicy="no-referrer"`. Never download, copy, cache, re-host or upload one, and never run
  them through an image optimiser.
- Nothing is downloaded or licensed by this tool. **Accept** opens the item page in a new tab; the
  person licenses and downloads it.
- No watermarked preview reaches a production build: the overlay is development only, and
  `slots.py check` fails the build while any slot is not licensed.
- Do not analyse the images with AI. Choose from titles and the person's eye.

All scripts are in `scripts/` (relative to this folder), Python standard library only. The slot file
is `envato-slots.json` at the project root (`--slots-file` or `$ENVATO_SLOTS_FILE` to change it).

## Steps

1. `slots.py init`, then for each place `slots.py add <slot> --where "Home, hero" --query "..." --type photos`.
2. Search with the `stock-asset-gallery` skill's tools (`search_photos` and so on) and save the
   tool output as it came back. Fetch **12 to 18 candidates per slot** (two or three result pages), so
   the person has plenty to choose from before they ever need to ask. `slots.py fill <slot> <file|->`
   reads the first page of raw output (or a JSON list of `{title, author, link, img}`); each further page
   goes in with `slots.py fill <slot> <file|-> --append`, which adds only new item codes and leaves the
   choice, crop, look and state alone. `fill` without `--append` replaces the list and keeps the current
   choice if it is still present.
3. Put `data-envato-slot="<slot>"` on the element: an `<img>`, or any element drawn with a CSS
   background image (add `data-envato-slot-kind="background"`). Keep the site's own image as the
   production rendering. In development only, load `http://127.0.0.1:47616/overlay.js` with `defer`.
4. Run `slots.py serve --origin http://localhost:<dev port>` (repeat `--origin` for more). It listens
   on 127.0.0.1 only, answers only the named origins, and saves the person's choices to the slot file.
5. The person clicks a slot in the browser to open its strip: Images (6 candidates at a time), Position
   (focus puck, zoom, fill or fit, flip, corner radius), Colour, Scrim, Effects, Compare, Lock and the
   Envato button (opens the item in a new tab and marks the slot accepted). Each treatment drawer has its
   own Reset. Everything saves to the slot file, including the optional `look`. `slots.py list` shows
   where things stand; `slots.py accept <slot>` does the same from the terminal. Swatches come from the
   slot file's optional top-level `"palette"` (a list of `#RRGGBB`): set it to the site's brand colours.

   **"More candidates for slot X"**: when the person pastes that line (the strip's More button copies
   it once every candidate in the file has been shown), search again for that slot with the next result
   pages (or a variation of its query), then `slots.py fill X <file> --append`. Tell them to open the
   Images drawer and press More. Never swap the candidates out from under a locked or accepted slot.
6. After they license and download: `slots.py swap --from ~/Downloads --to public/images/envato`
   (`--dry-run` first if unsure). It matches by item code, then link slug, takes the largest image
   from a zip safely, copies (never moves) into `--to`, and marks the slot licensed. A slot with no
   or several matches is left alone and the command prints `swap --slot X --file PATH`.
   `--resize` shrinks to 2400 px with `sips` on macOS.
7. A licensed slot is rendered by the site itself from its `file`, saved crop and saved `look`: render
   them with the same CSS the overlay used (see `references/slot-file.md`) so what was set while
   drafting is what ships. The overlay leaves licensed slots alone, and the helper accepts only `look`
   and `crop` changes for them, never `index` or `state`. Add
   `slots.py check` as the build's first step (and `check --scan out` after it) so nothing ships early.

See `references/slot-file.md` for the file format and the helper's rules.
