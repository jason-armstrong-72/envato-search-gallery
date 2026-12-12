---
name: stock-asset-gallery
description: Search Envato and show stock photos, images and graphics as a gallery to pick from. Use for "search Envato", "find me a photo", "stock image", "I need an image for ...", or when a task needs stock imagery. Needs the Envato MCP server.
---

# Stock asset gallery

The Envato MCP server is **search only**. It returns titles, item links and watermarked
previews, and cannot download or license anything. This skill fills the gap between a
raw list of links and a full search on elements.envato.com: run the search, show the
previews in one page, let the user pick, hand back the Envato link.

This is an unofficial tool, not affiliated with or endorsed by Envato. Read "Keeping to Envato's
terms" below before the first search: those rules are not optional.

## Steps

1. **Choose the search tool** for the asset type: `search_photos`, `search_graphics`,
   `search_stock_video`, `search_fonts` and so on (`search_` plus the type, hyphens to
   underscores). Avoid `search_items`, which is deprecated.
2. **Tell the user the filters available for that type before searching**, one line, only
   the ones likely to matter (photos: orientation, number_of_people, colors). The full
   list is in `references/filters.json`. If the request already implies a filter ("portrait
   photos"), apply it and say so.
3. **Search.** Set `perPage` to the number of images asked for. Default 10, maximum 20
   per call; for more, request further `page`s and merge, up to 60 results for one request.
   Default `sortBy` is `popular`; use `relevance` when the user described something specific.
4. **Write the results to a JSON file** in a temp directory (see `references/example-input.json`).
   The file is an object whose list is under the key `results` (not `items`), with optional
   `query`, `asset_type`, `sort` and `filters` beside it. From each card in the tool result take the image `src` as `img`, the image `alt` as
   `title`, the "by ..." text as `author`, and the link button's `url` as `link`.
   **Copy every `img` URL whole, including the trailing `&s=<signature>`.** The CDN
   rejects a truncated URL with "Wrong signature", and the script will say so.
5. **Build the gallery** (only if Python is available; see "No Python" below):

   ```bash
   python3 scripts/build_gallery.py /tmp/asset-results.json
   ```

   The path is relative to this skill's folder. The script writes one HTML file (fonts load
   from Google Fonts) to `~/.cache/stock-asset-gallery`, and starts (or reuses) a small local
   server so the page has an `http://localhost` link. It does not download the previews: the
   page points at each signed URL and the user's browser loads it, so no copy is made or kept. It does **not** open a
   browser: a browser stealing focus while the user is in another app is annoying. Add
   `--open` only if the user asks for it. Standard library only, no install step. It prints
   an `open:` line holding the link. The look is Jason Armstrong's design system: the page inlines the installed skill's
   `tokens.css` and `components.css` (`$JA_SKILL`, else `~/.claude/skills/jason-armstrong-design-system`),
   and falls back to the bundled copy in `themes/ja/` when the skill is missing. The build prints one
   line saying which it used.
6. **Report** the count and give the gallery as a clickable markdown link built from the
   `open:` line, for example `[Open the gallery](http://localhost:53012/x.html)`. In VS Code
   the click opens the page in a side panel. If the `open:` line is a `file://` link, the
   server could not start: give the link and say it may need copying into a browser. Gallery
   pages older than 7 days are deleted on each build and when the server starts; other files in
   that folder are left alone. Skipped previews are listed by the script; mention them. A
   preview whose link has expired shows "Preview did not load" in the page: search again.
7. **When the user picks**, give the Envato item link(s) as clickable URLs. Licensing and
   download happen on elements.envato.com, and that needs an active Elements subscription.
   Do not try to fetch the full-size image.

## The local server

One server is shared by every session on the machine, so several sessions do not start
several. It serves only `~/.cache/stock-asset-gallery`, listens on `127.0.0.1` (not the network), and
exits by itself after an hour with no request. A tab already open keeps working after the
server stops, as long as the machine is online to load the previews; only a fresh click on an
old link needs a new build. Manage it with `python3 scripts/gallery_server.py status|stop`.

## Keeping to Envato's terms

The Envato Elements User Terms (revised 2026-11-10) apply to every search, signed in or not,
together with the Fair Use Policy (revised 2026-10-05) and the Acceptable Use Policy (revised
2026-12-07); all three were read on 2026-12-13. They do not allow scripts or bots to reach Envato's
content except where Envato made them available, data or image gathering, copying or downloading
any part of the service, removing a watermark, using a preview for anything but judging whether an
item suits a project, or using Envato's assets to train, develop or enhance an AI model. So:

- **Search only through the Envato MCP tools,** called by you in the conversation. Never call
  the MCP endpoint, elements.envato.com or the image host from a script, `curl` or a browser
  automation tool.
- **Never download, save, screenshot, commit, attach or pass on a preview.** The gallery page
  links to it and that is the only use. Do not edit a preview, crop out its watermark, or put
  it in a mockup, deck, document or any finished work, even as a placeholder.
- **Keep searches small and asked for.** One search per thing the user asked for, 60 results
  at most for one request, and no loops that sweep categories, pages or keyword lists. If the
  user wants more than that, send them to elements.envato.com.
- **Do not build a dataset.** Do not store results across sessions, or compile lists of items or
  authors beyond the picks the user makes.
- **Never give a preview to an AI model.** Not as a reference image for an image generator (such
  as Nano Banana), not for captioning or analysis, not as training or tuning data. Do not open or
  look at the preview images yourself: work from the titles and the user's picks.
- **Licensing and download are the user's,** on elements.envato.com with their own
  subscription. Do not try to fetch a full-size file. If asked, remind the user that a licence
  covers one project, and that downloading items they do not intend to use, or stockpiling
  them, is against the Fair Use Policy.
- If a request would break one of these, say which rule and what the user can do instead.

## No Python

The gallery builder and the server are both Python, so without Python there is no gallery.
Check first: `python3 --version`. On macOS without the developer tools, `python3` is a stub
that pops up an install dialog, so check `xcode-select -p` first and skip the gallery if it
fails. If Python is missing, do not treat it as an error: skip steps 4 to 5 and report the
results as a plain list, each as a markdown link `[title](item link)` with the author, and
mention that a gallery page needs Python 3.8 or newer.

## Gallery behaviour

Click a thumbnail to enlarge it (arrow keys move between images, Escape closes). The
enlarged view is still the 600px watermarked preview, because the signed URL fixes the
size, so it is good for judging composition, not detail. Applied and available filters
are shown as chips. The page is static: to refine a search, ask the agent, which re-runs
the search and rebuilds the page. The page needs to be online to show its images.

The page has a Light, Dark and System switch (three icon buttons, top right). System is the
default and follows the display setting; the choice is remembered in the browser. The fonts are
linked from Google Fonts, so a page opened offline uses the system fonts.

## Notes

- Anonymous use works: no OAuth, and searching needs no subscription. Only licensing and
  downloading do.
- If the client already renders the MCP result as an image grid inline (Claude Desktop may
  do this), the gallery page is unnecessary. Say so and skip it.
- Only visual types have image previews. For music and sound effects, report titles and
  links as text instead.
- Previews are for review only. See "Keeping to Envato's terms".
- `references/filters.json` was written from the tool schemas on 2026-09-30. If a call is
  rejected for an unknown filter or value, the schema has changed: read the live tool
  definition and update the file.
