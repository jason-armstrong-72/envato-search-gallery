# The slot file

`envato-slots.json`, version 1. Every write is validated.

```json
{"version": 1, "slots": {"hero": {
  "where": "Home, hero", "query": "office", "type": "photos", "filters": {"orientation": "landscape"},
  "candidates": [{"id": "56AM565", "title": "...", "author": "...",
                  "link": "https://elements.envato.com/...-56AM565?utm_campaign=envato_mcp",
                  "img": "https://elements-resized.envatousercontent.com/..."}],
  "index": 0, "crop": {"x": 50, "y": 50, "zoom": 1}, "state": "draft"}}}
```

- `id` is the item code at the end of the link slug (6 to 8 uppercase letters or digits).
- Links must be `https://elements.envato.com/` item links; previews must be https on `envatousercontent.com`.
- `crop.x` and `crop.y` are a focal point in percent (0 to 100); `crop.zoom` is 1 to 3.
- `state`: `draft`, `locked`, `accepted`, `licensed`. Only `swap` sets `licensed`, adding `file`
  (project-relative), `source` (the download's filename) and `licensed_at` (ISO date).

## The helper

`slots.py serve` binds 127.0.0.1, accepts only Host `127.0.0.1` or `localhost` with its own port, and
only the Origins given with `--origin` (others get 403, no CORS headers). `POST /api/slots/<id>`
takes JSON up to 4 KB with any of `index`, `crop`, `state` (`draft`, `locked`, `accepted`). A licensed
slot cannot be changed through it. Files are written atomically with mode 0600.
