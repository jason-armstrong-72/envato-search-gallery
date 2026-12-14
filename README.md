# stock-asset-gallery

A Claude skill that turns a stock asset search on Envato into a quick visual gallery.

The [Envato MCP server](https://elements.envato.com/learn/envato-mcp-server) lets an AI
assistant search the Elements catalogue, but it returns a list of links. This skill sits
between that and a full search on elements.envato.com: the agent runs the search, builds one
HTML page of previews, you scan it, click an image to enlarge it, and follow the link to
Envato to license and download the original.

Unofficial. Not affiliated with or endorsed by Envato. Envato is named here only to say which
service the skill searches. Until version 0.10.0 this plugin was called `envato-search-gallery`;
see [Envato's terms](#envatos-terms) for why it changed and [CHANGELOG.md](CHANGELOG.md) for how to move.

The whole story of the plugin (why it exists, every feature, what it adds to Envato's own site,
how it keeps to Envato's terms and how it was built) is in [docs/about.md](docs/about.md).

## What you get

- A single HTML file (fonts from Google Fonts, no account), served on a local
  `http://127.0.0.1` link so the chat can hand you a clickable link. Your browser loads each
  preview straight from Envato; the page holds no copy of it.
- Every asset type Envato's MCP server searches, except 3D. Photos, graphics, templates, fonts and
  add-ons are image cards, stock video and video templates show their 16:9 cover, and music and
  sound effects are a list of titles with a link (Envato's MCP gives no audio preview). 3D is not searched: Envato's 3D search returns model
  files, not images. Ask for illustrations in a 3D look instead.
- **Boards.** Give a brief ("a hero photo, some b-roll and a calm track for a pharmacy launch")
  and the agent runs one small search per slot and builds one page with a section for each.
- **Pick and send.** Press Pick on what you like; a bar that stays in view counts them, and
  Send picks hands the shortlist back to the agent, which replies with the Envato links. Picks
  are remembered in the browser if you reload, for that address: if the server comes back on a
  different port, an unsent shortlist starts empty, but a sent one is safe with the agent. Opened as a file with no server, Send picks
  copies the list for you to paste into the chat.
- **Judge and export.** A Frame control lays a 16:9, 4:5, 1:1 or 9:16 frame over every preview
  to judge a crop, Compare shows two to four picks side by side, and Copy links or Download CSV
  take your picks away as links (never previews).
- **Refine without retyping.** Next page on each section, More like this on an enlarged image, and
  the values in the filters panel each copy a ready request to paste into the chat. The page never
  searches Envato itself.
- **Keep a board.** Name a board for a project and keep it, and the 7-day clean-up skips it and its
  picks. `gallery_server.py list` shows the pages on your machine.
- Click a thumbnail to enlarge it; arrow keys move between images, Escape closes.
- The filters available for that asset type, and any that were applied, shown as chips.
- A "View on Envato" link on every card.
- A Light, Dark and System switch (System follows the display setting, and the choice is
  remembered), and it holds together at phone width.
- The look is the JA design system: the page inlines its CSS and uses its components. See
  [Themes](#themes).

## Limits

- **Search only.** The Envato MCP server cannot download or license assets. You download
  from elements.envato.com, which needs an active Elements subscription. Searching does not.
- Previews are 600px and watermarked, so use them to judge composition, not detail.
- The page is static. To refine a search, ask the agent again.
- The page needs to be online to show its previews. Envato's preview links carry a signature but
  no expiry time: on 2026-12-13 all 11 previews on three pages still loaded 7 to 8 hours after
  their searches. How long they last beyond that is unknown; if one stops loading, the page says
  "Preview did not load", and searching again gives fresh links.
- Small searches only: up to 60 results for one request. For more, use elements.envato.com.
- No playback. Video shows its cover still and audio shows only its title; preview them on
  Envato.

## Install

Quick start, in a terminal with [Claude Code](https://claude.com/claude-code) installed:

```bash
claude mcp add --scope user --transport http envato https://mcp.envato.com/mcp
claude plugin marketplace add jason-armstrong-72/stock-asset-gallery
claude plugin install stock-asset-gallery@stock-asset-gallery
```

Then start a new Claude Code session; a session that was already open will not have the skill.

- The first command connects Envato's MCP server. Anonymous is enough: OAuth is optional and
  not needed for search.
- The other two install this skill as a plugin. The plugin install was tested from a clean
  folder against this repo on 2026-09-30.
- Needs `python3` (3.8 or newer). No packages to install.

Update or remove later:

```bash
claude plugin update stock-asset-gallery@stock-asset-gallery
claude plugin uninstall stock-asset-gallery@stock-asset-gallery
```

- `claude plugin update` prints "Restart to apply changes". Start a new session, or run
  `/reload-plugins` in the current one to switch hooks, MCP servers and LSP servers to the new
  version without stopping. Anything that runs as a monitor needs a full restart (this plugin
  has none).
- An update is only offered when the version in `.claude-plugin/plugin.json` changes. A change
  that does not bump the version does not reach installed copies.
- To see what is installed, run `claude plugin list` in a terminal. In the VS Code extension's
  chat panel, `/plugins` (plural) opens the Manage plugins dialog.

### Other environments

| Where you work | What to do |
| --- | --- |
| Claude Code in a terminal | The quick start above |
| VS Code extension | Nothing extra. The extension shares Claude Code's config, so run the quick start once in any terminal (VS Code's integrated terminal works) and start a new conversation |
| A team repo or CI | Use project scope so the setup travels with the repo, then commit the `.claude/settings.json` it writes (see below) |
| Claude Desktop | Connect the MCP server under Settings, Connectors, as a custom connector with the URL `https://mcp.envato.com/mcp` (OAuth fields empty; custom connectors need a paid plan). This skill has not been tested in Desktop, and Desktop may show the search results inline without it |
| Cursor and other agents | Not tested. The skill is a plain folder: `SKILL.md` instructions, a standard-library Python script and JSON references. Copy `skills/stock-asset-gallery` to wherever your agent loads skills or rules from. The agent needs the Envato MCP server and the ability to run Python |
| No agent at all | Run the script on its own (see below) |

Project scope, for a team repo:

```bash
claude plugin marketplace add jason-armstrong-72/stock-asset-gallery --scope project
claude plugin install stock-asset-gallery@stock-asset-gallery --scope project
```

This adds `extraKnownMarketplaces` and `enabledPlugins` entries to the project's
`.claude/settings.json`. The Envato MCP server is added separately (`claude mcp add` has its own
`--scope project` option).

Manual install, without the plugin system:

```bash
cp -R skills/stock-asset-gallery ~/.claude/skills/
```

### Using the script on its own

The gallery builder has no dependency on Claude Code. Give it a results file in the format of
[references/example-input.json](skills/stock-asset-gallery/references/example-input.json),
an object whose list of items is under the key `results`:

```bash
python3 skills/stock-asset-gallery/scripts/build_gallery.py results.json
```

It writes to `~/.cache/stock-asset-gallery`, starts a local server if one is not already running and
prints `open: http://127.0.0.1:PORT/...`. Nothing opens in a browser unless you add `--open`.
`--no-serve` prints a `file://` link instead, and `--out PATH` writes to a path of your choice
(also a `file://` link).

## Use

Ask for what you want:

> Search Envato for 10 landscape photos of a compounding pharmacy.

Or give it a brief and get a board:

> Find stock for a pharmacy launch: a hero photo, b-roll of a pharmacist at work, a clean sans
> font and a calm background track.

The agent mentions the relevant filters, searches, builds the gallery and gives you a link to
it. Click it: in VS Code it opens in a side panel, elsewhere in your browser. Pick an image, and
it hands you the Envato link. Galleries live in `~/.cache/stock-asset-gallery` and are deleted after
7 days; use `--out` to keep one.

### The local server

The link is `http://127.0.0.1` (not `localhost`, which another local program could answer first over IPv6), served by `scripts/gallery_server.py`, a small
standard-library Python server. It is the only thing this plugin leaves running, so here is
exactly what it does.

#### What it is

- **One server, shared.** Every session and every project reuses it. A new search checks for a
  live server first and only starts one if there is none.
- **Local only.** It listens on `127.0.0.1` and serves one folder, `~/.cache/stock-asset-gallery`,
  so nothing else on your network can reach it.
- **Private files.** The gallery folder and everything in it are readable only by you (folders 0700,
  files 0600), so other users on a shared Mac cannot read your briefs or picks.
- **Only gallery pages.** It answers only requests addressed to `localhost` or `127.0.0.1`, so a
  website cannot use DNS rebinding to read it. It serves only pages the builder made and its own
  state file: never the saved inputs or picks, and no folder listing. Every response carries a
  strict Content-Security-Policy (the page may talk only to this server, and only VS Code's own panels may frame it),
  `nosniff` and `no-referrer`.
- **It takes one kind of write: picks.** A page's Send picks button posts its shortlist to
  `/api/picks`, and the server saves it as `picks/<page>.json` in the same folder. It accepts that
  only from its own pages (the Host and Origin headers must name it on `localhost` or
  `127.0.0.1`, so another website cannot write there), only for a page the builder made, at most
  60 picks and 64 KB, and only `https://elements.envato.com/` item links. Picks files older than 7
  days are deleted, like the pages.
- **Nothing to install or approve** beyond Python. Claude Code may ask once to run the
  command; allowlist `python3 *gallery_server.py*`, `python3 *build_gallery.py*` and `python3 *picks.py*` to stop
  that.

#### It cleans up after itself, so there is nothing to manage

- **It does not run forever.** It exits on its own after an hour with no requests (the
  default; `--idle SECONDS` changes it). It checks every 30 seconds or less, then shuts down
  and removes its state file (`.server.json` in the gallery folder).
- **It does not start at login or survive a restart.** It is not a service. It starts when a
  search needs it, and a reboot or a crash simply ends it.
- **A dead server is not a problem.** The next search checks that the recorded process really
  is the gallery server (not a leftover file, and not another program that reused the port)
  and starts a fresh one if not.
- **An open page keeps working.** A tab you already have open does not need the server, only a
  network connection for the previews. Only opening a page afresh needs the server. The server prefers port 47615
  (set `STOCK_ASSET_GALLERY_PORT` to change it), so an old link keeps working after a restart. If that
  port is taken by another program it uses a free one instead, and an old link may stop working;
  ask the agent to search again.
- **Old pages are deleted.** Galleries older than 7 days are removed the next time one is
  built, and also whenever the local server starts (only pages the gallery builder made; other
  files in the folder are left alone). A gallery page is about 60 KB, so a
  machine that stops using the plugin keeps only a few small files.

The shutdown was tested on 2026-09-30 by starting the server with `--idle 60` and confirming
it had exited after about a minute and a half with no requests.

#### If you want it gone sooner

```bash
python3 skills/stock-asset-gallery/scripts/gallery_server.py status   # prints the port, or "not running"
python3 skills/stock-asset-gallery/scripts/gallery_server.py stop
```

The path is relative to the plugin folder. For a plugin install, that folder is under
`~/.claude/plugins/cache/stock-asset-gallery/`.

#### Where it works

- The link works where the browser runs on the same machine as the agent. Over SSH, in a dev
  container or in the Claude web app it will not, and you get a `file://` link or the plain
  list.
- **No Python 3?** Then there is no gallery. The agent checks first and gives a plain list of
  links instead. On macOS the system `python3` is a stub until the developer tools are
  installed, which the agent also checks.

#### What leaves your machine

Only two things: the search itself, which the agent sends to Envato's MCP server, and your
browser's request for each preview image when you open the page (sent with no referrer, so
Envato's image host does not see the page address). The scripts in this plugin make no request to
Envato at all, and the gallery server sends nothing anywhere.

### If the skill does not start on its own

Whether an agent picks a skill up from a plain request depends on what its skill list shows, and
some setups drop the descriptions from that list when there are many skills installed. An agent
may then call the Envato search tool directly and give you a text list instead of the gallery.
Two ways to make it certain:

- Run the command, which always uses the skill:

  ```text
  /stock-asset-gallery:asset-search 10 landscape photos of a compounding pharmacy
  ```

- Or name the skill in your request: "Use the stock-asset-gallery skill to find ...".

The plugin's commands are namespaced by plugin name, so the command above is the form that has
been tested. Some setups also accept the short `/asset-search`; try it and see.

## Asset slots

The `asset-slots` skill tries Envato stock previews in place on a page under construction. A slot
file names each place that wants an image; a small development-only overlay shows the watermarked
preview there. Clicking a slot opens a small strip of tools: choose among the candidates, set the
focal point and zoom, tune colour (black and white, tone, tint or duotone), a scrim and effects, compare
with the original and lock. The Envato button opens the item on
Envato so you license and download it yourself (the look you set is saved in the slot file and is
what the licensed file ships with); `slots.py swap` then copies your download in and
marks the slot licensed, and `slots.py check` fails the build while any slot is not. Previews are
hotlinked and never copied. In development, hover any other image for a "Find options" chip, or press
Find more in a slot's Images drawer: the request goes to the local helper and to a Claude Code session
listening with `slots.py wait`, which searches Envato, creates or fills the slot and reports back (the
strip shows Sent, Searching, N added; a green dot on the page's edge tab says a session is listening, and with none the request is
copied instead). A slim tab on the left edge opens a side panel that pushes the page aside: every slot, the request log and the License list (every locked image with its Envato item code, a project name to copy, Open next and Open all, and downloads that swap in by themselves when the helper runs with `--watch`). See `skills/asset-slots/SKILL.md` (#78, #81).

## Envato's terms

Read the terms yourself. This section is a reading of them on 2026-12-13, not legal advice, and
Envato has not reviewed or approved this tool. The documents read:

- [Envato Elements User Terms](https://help.elements.envato.com/hc/en-us/articles/360000629006-Envato-Elements-User-Terms), revised 2026-11-10.
- [Fair Use Policy](https://help.elements.envato.com/hc/en-us/articles/360000621743-Fair-Use-Policy), revised 2026-10-05.
- [Acceptable Use Policy](https://help.elements.envato.com/hc/en-us/articles/31035788503321-Acceptable-Use-Policy), revised 2026-12-07.
- [Envato Elements License](https://help.elements.envato.com/hc/en-us/articles/360000628966-Envato-Elements-License), revised 2026-10-06. It covers licensed items and says nothing about previews.

What they restrict, and what the tool does about it:

| The terms do not allow | What this tool does |
| --- | --- |
| Reaching Envato's content through scripts, bots or APIs Envato has not made available | Searches only through Envato's own MCP server, called by the agent in the conversation. No script here contacts Envato |
| Data or image gathering, and copying or downloading any part of the service | The builder downloads nothing. The page links to each preview and your browser loads it, as an MCP client does. No preview is stored |
| Using a preview for anything but judging whether an item suits your project | The page is for choosing only, says so, and the skill tells the agent never to save, edit or reuse a preview |
| Removing a watermark or other protective marking | Previews are shown exactly as Envato serves them |
| Unusual use patterns and bulk use | The skill limits a request to 60 results and forbids sweeps over pages, categories or keyword lists |
| Using Envato's sites or assets to train, develop or enhance AI models (Acceptable Use Policy) | Envato's terms do not address a model viewing a preview; this tool takes the strict reading. The agent never opens a preview, and the skill forbids giving one to any AI model, as a reference image or otherwise |
| Downloading items you do not intend to use, or stockpiling them (Fair Use Policy) | The tool downloads nothing. The skill reminds you that a licence covers one project |
| Making something that looks like an Envato Site (Acceptable Use Policy) | The page uses its own look and no Envato logo, and says it is unofficial |
| Image gathering and extraction (User Terms) | The page never reads a preview's pixels: there is no colour sorting or duplicate detection. Frames are drawn over a preview, which is shown unchanged |
| Using "Envato" or "Envato Elements" as a trademark or trade name without written consent | The plugin, skill, command, cache folder and settings were renamed in 0.10.0. Envato is named only to describe what is searched |

Two things remain a judgement call. The terms also bar building Envato's service into a product
provided to someone else, and bar any use they do not expressly permit. This plugin is free, has
no service of its own, and each person uses their own connection to Envato's MCP server, but only
Envato can say whether that is enough. If you use it at work, check with whoever handles your
licences.

Versions before 0.10.0 saved pages with embedded copies of previews in `~/.cache/envato-gallery`.
The first build with 0.10.0 or later deletes those pages. To do it by hand: `rm -rf ~/.cache/envato-gallery`.

## Themes

The page look is the JA design system (Jason Armstrong's), and the page has no values of its own. It
inlines the skill's `tokens.css` and `components.css` and is written only in its components, so a change
to the skill reaches the gallery on the next build.

- The skill is read from `$JA_SKILL` if that is set, else `~/.claude/skills/ja-brand-design-system`.
  If that folder or either CSS file is missing, the build uses the bundled copy in
  [themes/ja/](skills/stock-asset-gallery/themes/ja/), so the plugin works when installed alone. Each
  build prints one line saying which it used.
- The fonts are linked from Google Fonts, as the skill's recipe does: JA Brand uses Bricolage Grotesque,
  Inter and IBM Plex Mono. A page opened offline falls back to the system fonts.
- The brand logo, its alt text, height and placement come from the skill's `theme.json`. JA Brand has no
  logo, so its pages show none.
- The bundled copy is JA Brand too, so a page looks the same with or without the skill installed.
- Check that the bundled copy is in step with the skill with
  `python3 skills/stock-asset-gallery/scripts/check_theme_sync.py`; refresh it with `--update`. The test
  suite fails when the installed skill is ahead of the bundled copy, so a JA release cannot leave it
  behind unnoticed.
  [themes/README.md](themes/README.md) has the details.
- The look before the JA theme is kept at the git tag `classic-look`
  (`git show classic-look:skills/stock-asset-gallery/scripts/build_gallery.py`).

## Layout

```text
commands/asset-search.md      the /stock-asset-gallery:asset-search command
skills/stock-asset-gallery/
  SKILL.md                     what the agent does, step by step
  scripts/build_gallery.py     results JSON in, one HTML file out (stdlib only)
  scripts/gallery_server.py    shared local server for the pages and their picks, exits when idle
  scripts/picks.py             prints the picks a page sent back, as Markdown links
  scripts/check_theme_sync.py  checks the bundled JA copy against the installed skill, and refreshes it
  themes/ja/                   the bundled fallback copy of the JA skill: tokens.css, components.css,
                               GENERATED, theme.json and the logo files (no values of its own)
  references/filters.json      filters per asset type, from the MCP tool schemas
  references/example-input.json   the input shape, with a placeholder signature (cannot build)
  references/offline-input.json    a working input that uses local placeholder images, no network
  references/offline-images/       plain grey SVGs for the offline input
tests/                         unit tests (python3 -m unittest discover -s tests)
themes/                        theme README: where the look comes from and how to refresh the bundled copy
```

## Notes for maintainers

- Tests: `python3 -m unittest discover -s tests` from the repo root. `tests/test_browser.py` also drives
  the page in a headless browser through [agent-browser](https://github.com/vercel-labs/agent-browser) when it
  is installed (picking, reload, Send picks, the file fallback, frames and compare), and is skipped when it
  is not. The other tests build a gallery from
  `references/offline-input.json` (local placeholder images, so no network or Envato account) and check
  the title, one card per item, that the page inlines the JA skill's `tokens.css` and `components.css`
  verbatim, uses the media and lightbox components, links the two fonts and carries no CSS of its own
  beyond the recipe's body rules and two justified rules, and that the bundled fallback works when
  `$JA_SKILL` points at a missing folder. Run them with `JA_SKILL` set to a real skill and again with it
  pointing nowhere. An `img` that is a local path or `file://` URL is read from
  disk; a relative path is taken from the input file's folder.
- Preview URLs are signed. Truncating one (dropping the trailing `&s=` token) makes the image host
  answer "Wrong signature". The script never requests a preview, so it cannot see that answer: it
  skips an `img` with no `s=` value and says why, and the page shows "Preview did not load" for one
  the browser cannot load.
- The builder must stay free of any code that downloads (`tests/test_offline_build.py` checks). See
  [Envato's terms](#envatos-terms) before adding a feature that touches previews.
- `references/filters.json` was written from the tool schemas on 2026-09-30. Envato may add
  or change filters; the file needs refreshing when they do.
- Previews are for review. Do not commit, save or redistribute them. See [Envato's terms](#envatos-terms).
