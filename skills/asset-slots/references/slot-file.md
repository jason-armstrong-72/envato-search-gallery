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
- `palette` (top level, optional): up to 12 `#RRGGBB` colours the overlay offers as swatches for tint,
  shadows and highlights. Without it the overlay uses its own defaults.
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

## The helper

`slots.py serve` binds 127.0.0.1, accepts only Host `127.0.0.1` or `localhost` with its own port, and
only the Origins given with `--origin` (others get 403, no CORS headers). `POST /api/slots/<id>`
takes JSON up to 4 KB (a full look with crop is under 1 KB) with any of `index`, `crop`, `state`
(`draft`, `locked`, `accepted`) and `look`. A posted `look` is checked, then merged over the saved one
group by group (`{"scrim": {"angle": 90}}` changes only the angle). A body with any problem changes
nothing. A **licensed** slot may still take `crop` and `look`, because they are only CSS on the
licensed file, but never `index` or `state` (swap alone settles those): a body with either is refused
whole. Files are written atomically with mode 0600.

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
