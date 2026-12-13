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
   tool output as it came back. `slots.py fill <slot> <file|->` reads that raw output, or a JSON list
   of `{title, author, link, img}`. It dedupes by item code and keeps the current choice if still present.
3. Put `data-envato-slot="<slot>"` on the element: an `<img>`, or any element drawn with a CSS
   background image (add `data-envato-slot-kind="background"`). Keep the site's own image as the
   production rendering. In development only, load `http://127.0.0.1:47616/overlay.js` with `defer`.
4. Run `slots.py serve --origin http://localhost:<dev port>` (repeat `--origin` for more). It listens
   on 127.0.0.1 only, answers only the named origins, and saves the person's choices to the slot file.
5. The person cycles, sets focus (click or drag on the image), zooms, locks and accepts in the browser.
   `slots.py list` shows where things stand; `slots.py accept <slot>` does the same from the terminal.
6. After they license and download: `slots.py swap --from ~/Downloads --to public/images/envato`
   (`--dry-run` first if unsure). It matches by item code, then link slug, takes the largest image
   from a zip safely, copies (never moves) into `--to`, and marks the slot licensed. A slot with no
   or several matches is left alone and the command prints `swap --slot X --file PATH`.
   `--resize` shrinks to 2400 px with `sips` on macOS.
7. A licensed slot is rendered by the site itself from its `file` and saved crop. Add
   `slots.py check` as the build's first step (and `check --scan out` after it) so nothing ships early.

See `references/slot-file.md` for the file format and the helper's rules.
