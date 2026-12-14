# The slot file

`envato-slots.json`, version 1. Every write is validated.

```json
{"version": 1, "slots": {"hero": {
  "where": "Home, hero", "query": "office", "type": "photos", "filters": {"orientation": "landscape"},
  "candidates": [{"id": "56AM565", "title": "...", "author": "...",
                  "link": "https://elements.envato.com/...-56AM565?utm_campaign=envato_mcp",
                  "img": "https://elements-resized.envatousercontent.com/..."}],
  "index": 0, "crop": {"x": 50, "y": 50, "zoom": 1}, "state": "draft",
  "look": {"fit": "fill", "flip": false, "radius": 0, "bw": false, "saturation": 100, "brightness": 100,
           "contrast": 100, "warmth": 0,
           "tone": {"mode": "none", "tint": "#C1B065", "strength": 40, "shadows": "#23272E", "highlights": "#C1B065"},
           "scrim": {"on": false, "angle": 180, "strength": 60, "reach": 60},
           "effects": {"opacity": 100, "blur": 0, "vignette": 0}}}},
 "palette": ["#23272E", "#C1B065", "#FFFFFF"]}
```

- `id` is the item code at the end of the link slug (6 to 8 uppercase letters or digits).
- Links must be `https://elements.envato.com/` item links; previews must be https on `envatousercontent.com`.
- `crop.x` and `crop.y` are a focal point in percent (0 to 100); `crop.zoom` is 1 to 3.
- `selector` and `page` (per slot, optional text of at most 300 characters): where on the site the slot
  came from, set by `slots.py add --selector --page` when it was made from "Find options".
- Lock freezes the whole slot, enforced by the helper: `POST /api/slots/<id>` on a slot in state `locked` or
  `accepted` answers 409 for any change to `index`, `crop` or `look`, unless the same body sets `state` to
  `draft` (the unlock is applied first, then the other fields). A body that changes only `state` is fine.
  Licensed slots keep their own rule (crop and look only). The overlay disables every control while locked.
- `kept` (per candidate, optional): `true` when the person kept it with the bookmark. Anything else is refused;
  absent means not kept.
- `removed` (per slot, optional): up to 300 item codes the person took out of this slot, oldest first. `fill`
  and `fill --append` never bring one back (they say how many they skipped). The full record of each removed
  candidate lives in `.envato-slots/removed.json` (0600, by slot: `{"at": position, "c": candidate}`), not in
  the slot file, so the file stays small and Undo and Restore all work after a reload or a helper restart.
- `palette` (top level, optional): up to 12 `#RRGGBB` colours the overlay offers as swatches for tint,
  shadows and highlights. Without it the overlay uses its own defaults.
- `style` (top level, optional): the site's style note, `{"aim": "calm, warm, candid", "avoid": ["halloween",
  "polygraph"]}`. Checked strictly on every write: only `aim` (text, 1 to 120 characters) and `avoid` (at most 30
  words or short phrases of 1 to 40 characters) and `looks` are allowed. `looks` is optional, keyed by `photo` and
  `illustration`, each `{"medium": text (40 characters), "words": [up to 6 words of 20 characters], "filters":
  {...}}` (at least one key). Filters must be ones that type's search takes: photo `orientation`, `colors`,
  `number_of_people`; illustration `categories`, `is_vector`, `is_layered`, `part_of_pack`, `is_tileable`,
  `is_animated`, `graphics_file_types`, `graphics_applications_supported` (no colour filter). Values are
  true/false, a number 0 to 100, text, or a list of up to 10. `slots.py style --look TYPE [--medium T] [--words a,b]
  [--filter K=V] [--unfilter K]` sets, `--clear-look TYPE` removes. Files without `looks` load as before.
  `slots.py query "SCENE" --type T` prints 2 or 3 wordings within 60 characters with their filters. `slots.py style [--aim T] [--avoid a,b] [--clear]`
  sets and shows it. `slots.py fill` drops candidates whose title holds an avoid entry: the whole word or
  phrase, any case, with a plain plural (`clown` drops "Clown" and "Clowns", not "Clowning" or "Clownfish"),
  before the dedupe and the limit of 60, and prints how many and which. `--keep-avoided` keeps them.
- `license_project` (top level, optional): the project name Envato asks for at each download. Text of 1 to 80
  characters, one line, no control characters, no leading or trailing space; anything else is refused on every
  write. Without it the overlay shows the site's `package.json` name made readable, else the folder name.
  `slots.py project [NAME] [--clear]` sets and shows it.
- `look` (per slot, optional, may be partial; a missing field means its default, shown above). Checked
  strictly on every write: unknown fields, wrong types, out-of-range numbers and any colour that is not
  `#RRGGBB` are refused.
  - `fit` `fill` or `fit`; `flip` true or false; `radius` 0 to 48 (px); `bw` true or false.
  - `saturation`, `brightness`, `contrast` 0 to 200 (100 is unchanged); `warmth` -100 to 100.
  - `tone.mode` `none`, `tint` or `duotone`; `tone.tint` colour and `tone.strength` 0 to 100 for tint;
    `tone.shadows` and `tone.highlights` colours for duotone (black and white is ignored under duotone).
  - `scrim.on`; `scrim.angle` 0 to 359 (the direction of the dark end, 0 is the top); `scrim.strength`
    0 to 100; `scrim.reach` 10 to 100.
  - `effects.opacity` 0 to 100; `effects.blur` 0 to 20 (px); `effects.vignette` 0 to 100.
- How a look is drawn (the overlay and a licensed slot use the same CSS): the image gets
  `object-fit` (`cover` or `contain`), `object-position` and `transform-origin` at the crop point,
  `transform: scale(zoom) scaleX(-1 if flipped)` and
  `filter: saturate() brightness() contrast() [grayscale(1) unless duotone] [url(#duotone)] [blur()]`.
  Over it, in order: a warmth layer (`soft-light`, orange or blue, opacity warmth/100 * 0.6), a tint
  layer (`color` blend) when the tone is tint, the scrim as
  `linear-gradient((angle+180)deg, rgba(35,39,46,s) 0%, rgba(35,39,46,s*0.55) reach*0.45%, rgba(35,39,46,0) reach%)`
  where `s` is strength/100, and a vignette `radial-gradient(ellipse at center, transparent 45%, rgba(0,0,0,v/100) 100%)`.
  The whole box takes `opacity` and `clip-path: inset(0 round radius)`. Duotone is an SVG filter: a
  luminance `feColorMatrix` then a `feComponentTransfer` table from the shadows to the highlights colour.
- `state`: `draft`, `locked`, `accepted`, `licensed`. Only `swap` sets `licensed`, adding `file`
  (project-relative), `source` (the download's filename) and `licensed_at` (ISO date).
- "Project-relative" means relative to the project root: `--root`, else `$ENVATO_SLOTS_ROOT`, else the
  current folder. `swap` writes and records files from it and `check` looks for them there, so a slot
  file kept outside the project still agrees with itself.

## Candidate `why`

A candidate may carry `why`: `author` (same author as a locked image of that type), `series` (title shares a
locked author's two-word-or-longer prefix or suffix) or `terms` (shares a style term such as flat, isometric,
candid). Anything else is refused; it is absent when nothing matched. `fill` sets it and orders by it: (1) a locked author and a locked style term or series, (2) a term or series
without the author, (3) a locked author with no matching term, (4) the rest; with no locked terms at all an
author alone is group 1. Each group is in arrival order, and ranking happens before the 60 candidate cut. The
slot's own choice is left out of the lock so a refill never moves it, `--append` ranks only the new results, and
`--no-rank` skips it.
The context's `lock` key: `authors` (with counts), `medium`, `mediumFrom`, `terms`, `series`, `packWords`,
`source`, `filters`, `suffix`, and a `hint` when the type has no look.

## The search context

`slots.py context SLOT` (or `--page P --selector S` for a slot not made yet, `--type photo|illustration|video|3d`
to override the slot's type) prints JSON, and `slots.py wait` adds the same thing to a request as `context`:

```json
{"slot": "card-3", "page": "/", "selector": "#how-it-works > div > ...", "type": "photo", "tool": "search_photos",
 "note": "A brief that asks for 3D uses search_3d.",
 "style": {"aim": "calm, warm", "avoid": ["halloween"]},
 "colors": ["black", "yellow", "white"], "colorFilter": ["yellow"],
 "neighbours": [{"slot": "card-1", "state": "locked", "title": "Warm candid cafe meeting"}],
 "chosen": [{"slot": "card-1", "title": "Warm candid cafe meeting"}],
 "reuse": ["warm", "candid", "cafe", "meeting"], "skip": ["spooky", "mask"],
 "limits": {"searchTerms": 60, "perPage": 20, "filters": ["orientation", "colors", "number_of_people"]}}
```

- `colors` is the palette as Envato's colour values (`pink red orange yellow green teal blue purple brown
  black grey white`) by hue, saturation and lightness, no repeats, palette order; `colorFilter` leaves out
  black, white and grey.
- `tool`: `photo` (and `photos`) `search_photos`, `illustration` `search_graphics`, `video` `search_stock_video`,
  `3d` `search_3d`.
- `neighbours`: slots on the same `page` with a `selector` of the same number of ` > ` segments that shares
  its leading segments for at least half of them (and at least 2): one row of cards is one section.
- `chosen`, `reuse`: the chosen candidate of the slot itself and of each neighbour that is locked, accepted or
  licensed, and its title words (lowercase, without stop words, numbers and generic stock words, at most 12).
- `kept`, `removedCount`: the titles of the slot's kept candidates, and how many were removed. Kept titles are the
  strongest signal: their words come first in `reuse`, before the chosen titles' words.
- `skip`: title words of the candidates the person removed from this slot (read from `.envato-slots/removed.json`)
  that are not in `reuse`, at most 12. This replaces the old guess from the candidates before `index`.

## The helper

`slots.py serve` binds 127.0.0.1, accepts only Host `127.0.0.1` or `localhost` with its own port, and
only the Origins given with `--origin` (others get 403, no CORS headers). `POST /api/slots/<id>`
takes JSON up to 4 KB (a full look with crop is under 1 KB) with any of `index`, `crop`, `state`
(`draft`, `locked`, `accepted`) and `look`. A posted `look` is checked, then merged over the saved one
group by group (`{"scrim": {"angle": 90}}` changes only the angle). A body with any problem changes
nothing. A **licensed** slot may still take `crop` and `look`, because they are only CSS on the
licensed file, but never `index` or `state` (swap alone settles those): a body with either is refused
whole. Files are written atomically with mode 0600.

The same endpoint takes four lists of item codes (at most 60 each): `keep` and `unkeep` (set or clear `kept`),
`remove` (out of `candidates`, into `removed` and the private record; `index` follows the candidate that was
showing, or the next one left, else the last) and `restore` (back from the record, in their old places).
Unknown ids are refused (400); removing every image is refused. A locked, accepted or licensed slot answers
409 to all four, unless the same body sets `state` to `draft`. With `index` in the same body, `index` counts in
the list as it will be. Command line mirrors: `slots.py keep|unkeep|remove SLOT ID...`, `restore SLOT ID...|--all`.

`slots.py fill <slot> <file|-> --append` adds candidates (deduped by item code, at most 60 per slot)
without touching the choice, crop, look or state, so more result pages can be fetched up front.

## The request queue (live link)

Beside the slot file, `.envato-slots/` (mode 0700) holds `requests.json` (0600, written atomically, the
last 200 requests) and `token` (0600, rewritten each time `serve` starts). Add `.envato-slots/` to the
project's `.gitignore`. A request:

```json
{"id": "9f3c1a07b2de", "created": "2026-12-14T01:32:07Z", "action": "find", "type": "photo",
 "brief": "a calm office", "state": "pending",
 "target": {"page": "/", "selector": "main > section:nth-of-type(1) > img", "kind": "img",
            "src": "/images/hero.jpg", "alt": "...", "nearby": "Heading | text near it", "width": 400, "height": 240}}
```

`action` is `find` (with `target`) or `more` (with `slot`); `type` is `photo`, `video` or `illustration`;
`brief` is at most 300 characters; `state` is `pending`, `claimed`, `done`, `cancelled` or `failed`. A
finished request also carries `added`, `query`, `slot` and `message`. Strings are capped and cleaned
server-side (`alt` and `nearby` are cut, the rest refused when too long); at most 20 are open at once.

Helper endpoints. The page (the named `--origin` only): `POST /api/requests`, `GET /api/requests` (the
last 20), `POST /api/requests/<id>/cancel`, `GET /api/listener` (`{"listening": bool}`: true while a
long-poll is open or one was answered in the last 75 seconds). The listener (header `X-Slots-Token`, no
`Origin`; a wrong or missing token, or any browser origin, gets 403): `GET /api/next?wait=S` (long-poll up
to 50 s: the oldest pending request, now claimed, or 204), `POST /api/requests/<id>/done` and `/fail`.
The CLI wraps these: `slots.py wait`, `done`, `fail`, `requests`.

## The License tab's endpoints and watch mode

The page (the named `--origin` only; others get 403): `GET /api/license` returns `{project, custom, folder, watching,
problem, now, rows: [{slot, item, state, opened_ago, file, files, problem}], all_done}`, where `state` is `ready`,
`opened`, `downloaded` or `placed` (the slot is licensed). Asking also tells the watcher the list is open.
`POST /api/license/opened` `{"slots": [ids]}` records that those rows were opened on Envato, in
`.envato-slots/license.json` (0600); only a locked or accepted slot with a chosen item has a row, and the record
holds only while that item is chosen. `POST /api/license/project` `{"name": text|""}` sets or clears
`license_project`. `POST /api/slots/<id>/file?name=NAME` takes the raw bytes of a picked image
(`application/octet-stream`, up to 100 MB, a JPEG, PNG, WebP or TIFF checked by extension and first bytes, never a zip)
for a locked or accepted slot and installs it as `swap --slot --file` would. No listener token endpoint changed.

Watch mode (`serve --watch`, or `swap --watch` on its own): each poll, for each locked or accepted slot, files in
`--from` that match (item code in the name, then the name slug) are looked at; exactly one match whose size and time
have not changed for `--settle` seconds (default 2) is installed with the slot's crop and look kept and the slot
marked licensed. `.crdownload`, `.part`, `.download` and hidden files are ignored; none or several matches leave the
slot alone and are reported. Inside `serve` it runs only while the page has asked for `/api/license` in the last
10 seconds. Assumption not yet verified with a paid account: Envato's file names contain the item code.
