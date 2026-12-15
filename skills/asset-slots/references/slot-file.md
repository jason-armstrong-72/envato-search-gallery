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
- `slots.py add <slot>` with an id that exists is refused and the file is left as it was. `slots.py add <slot> --update`
  changes only the given fields (`--where`, `--query`, `--type`, `--filters`, `--selector`, `--page`) and keeps the
  candidates, `kept`, `removed`, `searches`, `style`, `look`, `crop`, `index` and `state`. It is refused on a slot that is
  `locked`, `accepted` or `licensed` (unlock it first). A `--type` of another kind drops the slot's style link.
- Lock freezes the whole slot, enforced by the helper: `POST /api/slots/<id>` on a slot in state `locked` or
  `accepted` answers 409 for any change to `index`, `crop` or `look`, unless the same body sets `state` to
  `draft` (the unlock is applied first, then the other fields). A body that changes only `state` is fine.
  Licensed slots keep their own rule (crop and look only). The overlay disables every control while locked.
- `kept` (per candidate, optional): `true` when the person kept it with the bookmark. Anything else is refused;
  absent means not kept.
- `searches` (per slot, optional, written by `slots.py done`): the slot's search history, newest first, at most 20
  entries of `{"query", "added", "when" (UTC), "kind", "style" (an id, "none" or null), "action" (find, more or like), "brief" (the request's brief, may be empty; older entries lack it)}`.
  A cancelled request records nothing. Files without it load as before. For a slot with no `searches` yet, the page
  is shown the history its answered requests left in the request log (`/slots.json` adds it; the file is not rewritten),
  and the first new search keeps those entries under it.
- `type` and `style` (per slot) can also be set from the page with `POST /api/slots/<id>`: `type` is photo,
  illustration or infographic; `style` is a style id of the slot's kind, `"none"`, or null to follow the default.
  A locked, accepted or licensed slot refuses both; a style of another kind is refused; changing the kind drops a
  style link of the old kind.
- `removed` (per slot, optional): up to 300 item codes the person took out of this slot, oldest first. `fill`
  and `fill --append` never bring one back (they say how many they skipped). The full record of each removed
  candidate lives in `.envato-slots/removed.json` (0600, by slot: `{"at": position, "c": candidate, "g": group id, "t": time}`; `g` and `t` are the same for every image one
  action removed, so "Clear the rest" is one group, and a record without them counts as a group of one), not in
  the slot file, so the file stays small and Undo and Restore all work after a reload or a helper restart.
- `palette` (top level, optional): up to 12 `#RRGGBB` colours the overlay offers as swatches for tint,
  shadows and highlights. Without it the overlay uses its own defaults.
- `style` (top level, optional): the site-wide note, `{"avoid": ["halloween", "polygraph"], "aim": "calm"}`. Only
  `avoid` (at most 30 words or short phrases of 1 to 40 characters; applied to every `fill`), `aim` (text, 1 to 120
  characters; a note, never added to a search) and the older `looks` (see Migration) are allowed.
  `slots.py style [--aim T] [--avoid a,b] [--clear]` sets and shows it. `slots.py fill` drops candidates whose
  title holds an avoid entry (the site's, and the slot's style's own): the whole word or phrase, any case, with a
  plain plural (`clown` drops "Clown" and "Clowns", not "Clowning" or "Clownfish"), before the dedupe and the limit of
  60, and prints how many and which. `--keep-avoided` keeps them.
- `styles` (top level, optional): any number (at most 40) of named styles, keyed by an id (lowercase letters,
  digits and hyphens, at most 40 characters):

  ```json
  "styles": {"flat-warm": {"name": "Flat warm", "kind": "illustration", "medium": "flat vector", "words": ["warm", "gold"],
                           "avoid": ["clown"], "filters": {"categories": "Illustrations", "is_vector": true}, "sort": "popular",
                           "reference": {"file": ".envato-slots/references/brand.png", "description": "our brand poster",
                                         "words": ["gold"], "source": "upload"}}},
  "default_style": {"illustration": "flat-warm"}
  ```

  `name` (1 to 40 characters) and `kind` are required. `kind` is `photo`, `illustration` or `infographic`, and a style
  cannot change kind. `medium` (40 characters), `words` (up to 6 of 20 characters), `avoid` (as above), `filters`,
  `sort` (`relevance`, `popular` or `latest`) are optional. Filters are those of the kind's search, checked by value;
  a filter of another kind is refused:
  - `photo` (`search_photos`): `colors` (pink red orange yellow green teal blue purple brown black grey white; one or a
    list), `orientation` (landscape portrait square), `number_of_people` (`No people`, `1 person`, `2 people`, `3+ people`).
  - `illustration` (`search_graphics`): `categories` (Backgrounds, Textures, Patterns, Icons, Objects, Illustrations;
    Illustrations when unset), `is_vector`, `is_layered`, `part_of_pack`, `is_tileable`, `is_animated`,
    `graphics_file_types` (JPG PNG JSON), `graphics_applications_supported` (Adobe Photoshop, Adobe Illustrator, Figma,
    Sketch, Affinity). There is no colour filter.
  - `infographic` (`search_graphic_templates`, always with `categories: "Infographics"`, which is set by the helper and
    refused as a style filter): `is_vector`, `is_layered`, `orientation`, `color_space` (RGB CMYK),
    `graphic_templates_applications_supported` (Adobe Photoshop, Adobe Illustrator, Adobe InDesign, Adobe XD, Figma,
    Sketch, Canva, Microsoft Word). Its `colors` filter is for logos only and is not offered.
  - All three: `searchTerms` at most 60 characters, `perPage` at most 20, `sortBy` relevance, popular or latest.

  `reference` is the style's reference image: `file` (a path under `.envato-slots/`, no absolute path, no `..`,
  an image extension, nothing from Envato), `source` (`upload` or `page`), optional `description` (200 characters)
  and `words` (as above: up to 6 style words read from the image). The rule: a reference is the person's own image,
  never an Envato preview or a licensed Envato file. The helper never opens or reads it; Claude opens that one file,
  once, only to write `words`. `query` puts the first three words in the first wording in place of the style's
  words, and gives that wording a `fallback` list (one reference word, then none; one that another wording already
  sends is listed under `fallbackSentAs`). Reference words that repeat the brief or medium, or do not fit in 60
  characters, are left out, and when none is left the style's words are used. CLI on `styles add` and `styles
  set`: `--ref FILE` (empty removes the reference; a new file starts as an upload, without the old description and words), `--ref-source`,
  `--ref-description`, `--ref-words a,b` (empty removes them).
- `default_style` (top level, optional): `{kind: style id}`, at most one default per kind, and a default applies only
  to slots of its kind (an illustration default never reaches a photo slot). A kind with no default means slots of that
  kind with no link search with the brief alone.
- `style` (per slot, optional): a style id of the slot's own kind, `"none"` (the brief alone), or absent (follow the
  default of the slot's kind, if there is one; a new slot is absent, so it gets the default, and changing the default
  moves every unlinked slot). A style of another kind is refused. `video` and `3d` slots take no style.
- Slot `type` must be `photo`, `illustration`, `infographic`, `video` or `3d` (also read: `photos`, `illustrations`,
  `graphic`, `graphics`, `infographics`, `videos`). `photos` is read as `photo`, in memory only: reading never rewrites
  the file. A `video` or `3d` slot still loads and swaps as before, but is left out of styles, ranking and `query`;
  `context` says so. Nothing is ever searched with Envato's 3D search.
- CLI: `slots.py styles list | show ID | add ID --name N (--kind K | --preset P) [--medium T] [--words a,b] [--avoid a,b]
  [--filter K=V ...] [--sort S] [--default] | set ID (same flags, merging; --unfilter K, empty value removes) | remove ID
  [--unlink] | default ID | default --clear [--kind K] | assign SLOT ID|none|default | presets | migrate`. `remove` is
  refused while slots link to the style unless `--unlink` (those slots then follow the default). The page's
  `POST /api/styles` takes `{action: "remove", id, unlink: true}` for the same; it answers 409 and changes nothing when a
  linked slot is locked, accepted or licensed (the error lists them). `styles presets` prints
  ready style bodies (flat vector, isometric, line art, 3D look, candid photo, studio photo, flat infographic) to start
  from; the person edits them. `slots.py style --look` and the related flags were removed: they say to use `styles`.
- Migration: a file with `style.looks` still loads and behaves as before (each look is read as the default style of its
  kind, id `<kind>-look`) without being rewritten. The first `styles` write, or `slots.py styles migrate`, turns each
  look into a named style ("Illustration look", "Photo look") marked default for its kind and removes `style.looks`; a
  filter value no search takes (for example a look that said `number_of_people: 1000`) is dropped with a note, and
  `number_of_people: 0` becomes `No people`. The site-wide `aim` was written for photos and leaked into illustration
  queries, so it is no longer added to any query. On the first migration only, it becomes the words of a default photo
  style (`photo-look`) when no photo look exists (split at commas, up to 6 words), and is then removed; otherwise it
  stays as a note. Until then it is not used.
- `slots.py query "SCENE" [--slot S | --type K] [--style ID|none] [--pack]` prints up to 3 wordings (4 with `--pack`).
  Each has `parts` (`text`, `from` brief, style or locked, and `start`/`end` character offsets in the untrimmed
  string), `searchTerms` (the composed string), `length`, `limit` (60), `fits`, `filters`, `sortBy` and, when it does not
  fit, `overflow` (characters over), `dropped` (the parts that end past the limit) and `searchTermsTrimmed` (whole style
  parts dropped from the end, the brief never cut mid-word). A brief that alone exceeds 60 has `briefTooLong` and a
  `problem`: it cannot be sent as it is. Nothing is cut silently.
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
`source`, `filters`, `suffix`, and a `hint` when no style applies. Authors and style terms are collected only from
slots with the same style as this one (the default counts for an unlinked slot); with no style, nothing is collected.

## The search context

`slots.py context SLOT` (or `--page P --selector S` for a slot not made yet, `--type photo|illustration|infographic|video`
to override the slot's type; `video` is there for old video slots only, since the page no longer asks for video) prints
JSON, and `slots.py wait` adds the same thing to a request as `context`:

```json
{"slot": "card-3", "page": "/", "selector": "#how-it-works > div > ...", "type": "photo", "tool": "search_photos",
 "style": {"avoid": ["halloween"]},
 "slotStyle": {"id": "candid", "name": "Candid", "kind": "photo", "medium": "candid", "how": "default"},
 "colors": ["black", "yellow", "white"], "colorFilter": ["yellow"],
 "neighbours": [{"slot": "card-1", "state": "locked", "title": "Warm candid cafe meeting"}],
 "chosen": [{"slot": "card-1", "title": "Warm candid cafe meeting"}],
 "reuse": ["warm", "candid", "cafe", "meeting"], "skip": ["spooky", "mask"],
 "limits": {"searchTerms": 60, "perPage": 20, "filters": ["colors", "orientation", "number_of_people"]}}
```

- `colors` is the palette as Envato's colour values (`pink red orange yellow green teal blue purple brown
  black grey white`) by hue, saturation and lightness, no repeats, palette order; `colorFilter` leaves out
  black, white and grey.
- `tool`: `photo` `search_photos`, `illustration` `search_graphics`, `infographic` `search_graphic_templates`, `video`
  `search_stock_video` (old video slots only); `3d` has none (`null`). `slotStyle` is the style that applies (`how`: `slot`, `default`) or null.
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
`restore_last: true` restores every image of the most recent removal group (the whole of a "Clear the rest",
or the one image of a single removal), which is what the page's Undo asks for after a reload.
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

`action` is `find` (with `target`), `more` (with `slot`) or `like` (with `slot`, refused when the slot has no kept
image); `type` is `photo`, `illustration` or `infographic` (`video` is refused; old entries still load). Optional:
`style` (an id of that kind, or `none`), `criteria` (filters of that kind, each checked) and `sort` (`relevance`,
`popular`, `latest`). `brief` is at most 600 characters; `state` is `pending`, `claimed`, `done`, `cancelled` or `failed`. A
finished request also carries `added`, `query`, `slot` and `message`. Strings are capped and cleaned
server-side (`alt` and `nearby` are cut, the rest refused when too long); at most 20 are open at once.

Helper endpoints. The page (the named `--origin` only): `POST /api/requests`, `GET /api/requests` (the
last 20), `POST /api/requests/<id>/cancel`, `GET /api/styles`, `POST /api/styles` and `GET /api/compose?slot=&kind=&style=&brief=` (the GETs are read only: the styles, each with
`resolved` (the filters a search with it really uses, and its sort or `relevance`) and `uses` (`linked`, `following` as its kind's default,
`total`), the `presets`, per-kind criteria, sorts and limits; and the first wording for a brief with its parts, length against 60, overflow and filters),
`GET /api/listener` (`{"listening": bool}`: true while a
long-poll is open or one was answered in the last 75 seconds). The listener (header `X-Slots-Token`, no
`Origin`; a wrong or missing token, or any browser origin, gets 403): `GET /api/next?wait=S` (long-poll up
to 50 s: the oldest pending request, now claimed, or 204), `POST /api/requests/<id>/done` and `/fail`.

`POST /api/styles` (the page's Origin, JSON, 8 KB, all under the helper's lock; an older `style.looks` file is migrated by the
first one, a GET never rewrites it) takes `{"action": ...}` and replies `{"ok": true, ...}` plus the body of `GET /api/styles` and
`skipped` (slot ids left alone). Errors: 400 with `error`, 409 for a style still linked.
`add` (`kind`, `name`, and `id`, `preset`, `medium`, `words`, `avoid`, `filters`, `sort`, `default`; the id comes from the name when
absent), `set` (`id` and the fields to change; the kind cannot change; `filters` replaces the whole object; an empty list, object or
string removes a field), `default` (`id`, or `kind` with `id: null` to clear), `remove` (`id`; 409 while any slot links to it),
`assign` (`id`, `"none"` for no style or null to follow the kind's default, and `slots`: a style of the slot's kind only; locked, accepted or licensed slots
are skipped and listed in `skipped`).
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
