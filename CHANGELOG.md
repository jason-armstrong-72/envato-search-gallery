# Changelog

Each release of the plugin gets a section here, newest first. The same notes go on the GitHub
Release for its tag (`v0.9.4` and so on). A change is listed under the version that first carried it
on `main`.

When a release changes the version in `.claude-plugin/plugin.json`, add its section in the same pull
request. After it merges, tag the merge commit and publish a GitHub Release with the same notes.

## Unreleased

## 0.14.0 (2026-12-16)

This release lets a style follow your own reference image, and makes the page overlay steadier on phones
and on pages that load it more than once. A style can now hold an image of yours as its reference: Claude
reads it once for a few style words and puts up to three of them into the search.

Things to know before you update:

- `slots.py add` with an id that already exists is now refused and changes nothing. To change a slot, use
  `slots.py add <slot> --update`, which changes only the fields you give.
- The gallery skill no longer searches 3D, because Envato's 3D search returns model files, not images. Ask for
  illustrations in a 3D look instead. An older gallery or board file with 3D items still builds.

### Added: style words from your own reference image (#153, #154)

- A style's reference image (your own image, never an Envato preview) now feeds the search. Claude opens that
  one file once and saves up to six style words with `slots.py styles set ID --ref-words a,b,c`. The first
  wording then takes the first three in place of the style's words.
- A wording with reference words carries fallbacks of one word, then none, for a search that comes back with
  fewer than 15 results. No search is sent twice.
- `styles add` and `styles set` take `--ref`, `--ref-source`, `--ref-description` and `--ref-words`.
- Why three words: in research on public domain museum images, style words in the search brought back more
  images in the reference's style, and a blind judge rated the first result 3.67 of 5 against 2.80. On a search
  that needs every word, the full word list returned nothing.

### Added

- A style in use can be removed from the Styles tab: the first click says how many images go to the default,
  the second removes it. Images that are locked, accepted or licensed keep the style and stop the removal (#134).

### Changed

- `slots.py add` with an id that already exists is refused and changes nothing, so adding a slot can no longer
  overwrite another. `slots.py add <slot> --update` changes only the fields given and keeps the candidates,
  kept, removed, searches and style (#94, #125).
- The gallery skill no longer searches 3D (#132).

### Fixed

- A page change could be lost when a command saved the slot file at the same moment. Every change to the slot
  file, from the page or from a command, now takes turns through a lock file beside it (#115, #126).
- Undo in the Images drawer after a page reload now brings back the whole last removal (every image a "Clear
  the rest" took out), not only the most recent single image (#129).
- On a phone, Compare and Lock move into a More menu, so the tool row and the Envato button fit the screen
  (#136, #140).
- On a phone, each slider's value now sits under its label in the Position, Colour, Scrim and Effects panes, so
  the value no longer spills out of its narrow column (#137, #141).
- Changing Tone while a tool switch is fading no longer cancels the switch, so the new tool's pane always
  appears (#139, #149).
- The image drawer always returns to its natural height after overlapping resizes: a resize started from
  inside another one, or while a tool switch is fading, no longer leaves it at a fixed height or drops the
  switch (#117, #127).
- Tearing the overlay down (the `asp-teardown` event) now removes every listener, timer, observer and pending
  request it added to the page, so loading the script again does not handle each event twice (#104, #128).
- Teardown also takes the frame, HUD and preview nodes off every slot and puts each slot element's classes,
  styles and attributes back as the page had them, so a restart attaches once on a clean page (#138, #151).
- The side panel's push now moves absolutely placed page elements anchored to the page's root, so they no
  longer stay under the drawer (#91, #130).
- The Next.js dev badge no longer covers the foot of the side panel: the Slots, Activity and Styles tabs scroll
  their last row clear of it, as the License tab already did (#131).
- The Search pane's two-column form was 2px wider than the strip it sits in; it now fits (#135).

### Tests and docs

- One layout check walks every strip pane, drawer tab and the Styles editor at 1280px, 390px and 360px, and
  reports anything that spills, overlaps or is cut off (#122, #135, #142, #143).
- The Images drawer browser tests wait for the overlay to be still in place of fixed sleeps, and once one fails
  the later ones are skipped by name (#150, #152).
- Two License tab tests no longer fail on a busy machine (#110, #124), and the helper test classes no longer
  re-run inherited tests, so each test runs once (#119, #133).
- The About page is up to date with this release and the reference image (#145, #156), and the docs and this
  changelog pass markdownlint (#147, #148, #157, #158).

## 0.13.0 (2026-12-15)

This release gives each image its own search and each site its own styles. A Search tool sets up one image's
search on the page and sends it to Claude, a Styles tab lists and edits the site's named styles, the Images
drawer becomes a shortlist you keep or clear, and every search says exactly what it will look for.

Things to know before you update:

- Older helpers may refuse slot files that carry the new `kept`, `removed` and `searches` fields. Update the plugin
  everywhere you run `slots.py` for a site before you use the new page tools on it.
- The site-wide aim is no longer added to searches, and `slots.py style --look` is gone: use `slots.py styles`.
  Files with the older single look per type still load; the first styles change turns each look into a named
  default style.
- Video cover and 3D search are gone. The page offers Photo, Illustration and Infographic, and "3D look" is an
  illustration style. Older video and 3D slots still load.
- A brief can now be up to 600 characters. A longer one is refused with a message, never cut short.

### Added: a Styles tab (#118, #121)

- A fourth panel tab, Styles, lists each style with its kind, words, a Default badge and how many images use it.
  New style starts from a preset of its kind or blank; the kind is fixed once made.
- An editor that saves as you change it: name, medium, words, words to avoid, the kind's criteria as pills and
  sort, Make default, and Remove (off while images link to the style, and it asks once before acting).
- Choose images: in a style's editor, click page images to add them to the style or put them back on their kind's
  default. Images of another kind and locked ones are dimmed.
- Each image's strip has a style picker (a style of its kind, Default, or No style), kept in step with the Search
  pane. Page images show their style while the Styles tab is open.
- The page keeps no search rules of its own: the helper sends each style's resolved filters, what its kind and
  medium imply, and what a search with no style uses. An "off" on a filter the medium implies (Vector only for a
  flat vector style) is kept.
- `GET /api/styles` and `POST /api/styles` (add, set, default, remove, assign) serve the page. Locked images are
  skipped and listed, never changed.

### Added: a Search tool for each image (#114, #116)

- A Search button in the strip opens a pane where you set up one image's search: Photo, Illustration or
  Infographic (saved on the image), the brief with a count against 600, the style, and the words Claude will search
  with the style's words marked and a count against 60. Words past 60 show in amber and are never cut.
- Criteria pills that follow the kind and start from the style, and a sort: Best match, Popular or Newest.
- Search again and "Find more like the N kept" send the search with its kind, style, criteria and sort.
- History for this image lists past searches with how many each added; clicking one puts its brief, kind and style
  back. Images made before this version show the searches their earlier requests left.
- Find options offers Photo, Illustration and Infographic. A locked image freezes the whole pane.
- Requests carry a style, criteria and sort, and a new `like` action. `GET /api/compose` gives the words to search.
  `slots.py done` keeps each image's last 20 searches.

### Added: named styles and three image kinds (#106, #109)

- A site holds any number of named styles (a medium, words, words to avoid, search filters, an optional sort), each
  for one kind: photo, illustration or infographic. One style per kind can be the default; each image follows the
  default, another style of its kind, or no style. Manage them with `slots.py styles` (`list`, `show`, `add`, `set`,
  `remove`, `default`, `assign`, `presets`, `migrate`).
- Infographics are searched in Envato's graphic templates, in the Infographics category. Each kind takes only its own
  criteria. Built-in presets: flat vector, isometric, line art, 3D look, candid photo, studio photo, flat infographic.
- Searches, ranking and the locked-author lead use the image's own style. `slots.py query` shows which words came
  from your brief and which from the style, and what does not fit in 60 characters.
- A slot's type is checked against a fixed list (#95).

### Changed: keep the candidates that fit, clear the rest (#107, #108)

- The Images drawer is a shortlist: about 110 px thumbnails, three across, in a taller drawer that scrolls, with every
  fetched image shown. A bookmark keeps an image ("7 kept of 18"), a filter shows All, Kept or Not kept, and "Clear
  the rest" removes everything not kept. Undo and Restore all bring images back, even after a reload. A removed
  image never returns in a later search for that image.
- Thumbnails say why they ranked ("Same author", "Matches style"). Keyboard: arrows move, Enter or Space tries,
  K keeps, Delete or Backspace removes, Z undoes. Claude reads kept and removed titles when searching again (#92).

### Fixed

- The drawer always settles back to its natural height after overlapping animations (#116).
- Near the window's right edge, the strip no longer widens past it: both edges ease together (#116).
- The Search pane's labels sit level with their controls, and the chosen kind shows as chosen (#116).
- The Styles editor's rows no longer overlap, and the four panel tabs fit (#121).
- The skill says to check the interface on placeholder pages or by measurements, never on a page that shows Envato
  previews (#109).

## 0.12.0 (2026-12-14)

This release makes asset slots a tool you can run a whole site through. Any image on a page can become a
slot, requests go straight from the page to your Claude session, searches follow the site's style and hold
one look across its images, a side panel lists every slot, the License tab takes the chosen images through
licensing in one pass, and the interface carries far less small text.

Things to know before you update:

- The slots pill at the bottom left is replaced by a tab on the left edge of the page.
- Lock now freezes a slot's position and look as well as its image.
- Start the helper with `slots.py serve --watch` if you want downloads swapped in for you.
- Set a look for illustrations (`slots.py style --look illustration ...`): without one, most results carry no
  style signal.

### Added: keep one visual style across a site (#102, #105)

- The style note can hold a look for photos and one for illustrations: a medium (flat vector, isometric), a few
  words and the search filters to use. Set it with `slots.py style --look`. Real searches showed that without a
  look most illustration titles carry no style at all, so Claude proposes one at setup.
- `slots.py query "scene" --type illustration` gives up to 3 wordings within the 60 character search limit, with
  the look and filters added (the site-wide aim is left out when the type has its own look). `--pack` adds a
  wording with `part_of_pack`, which narrows results to one or two large libraries.
- Once you lock an image, results by the same author that also show the locked style words come first, then
  style matches by other authors, then the same author alone, then the rest. Each is marked with why. Ranking
  happens before the 60 candidate limit. `fill` says how many are by a locked author; `--no-rank` turns it off.
- Still no looking at the images: style comes from titles, authors, filters and your choices only. The search
  guide explains the method, its limits and what 280 real results showed.

### Changed: a cleaner asset slots interface (#101, #103)

- Less small text. The slot count shows once (on the tabs and the tab on the left edge), not three times. Labels that
  repeated their own options are gone ("Fit", "Tone", "Colour", "Type"), "Corner radius" is "Radius", and the
  connection line is a dot with "Listening" or "Offline". Activity shows the query alone beside a search icon.
- Helper sentences moved to a tooltip on a small info mark: the Position hint, the Find options sentence and the
  Envato project name hint. Reset, Copy and the Find options chip on a page image are icons with a tooltip and keep
  their names for screen readers. On a touch screen a tap on an info mark shows it; Reset and Find options keep their
  words on a phone.
- One tooltip for the whole overlay: it shows on hover and on keyboard focus for any control, stays in the window
  and clear of the panel, and closes on Escape, scroll or moving away.
- A small "Preview" mark stays on the corner of every watermarked preview, on desktop and phone, so the terms are
  visible without a hover. A licensed slot has none.
- Shorter status lines: "Locked", "Filled; page not marked yet", "All N in place" (the rest is a tooltip),
  "Watching <folder>". Warnings, errors and the pop-up help are unchanged.

### Added: license every chosen image in one pass (#83, #89)

- The License tab now lists every locked or accepted slot, and every licensed one, with its picture and crop,
  where it sits, its title, its Envato item code and a status: Ready, Opened, Downloaded or In place. When every
  row is in place the tab says so and that the site can be built.
- Statuses only follow real events. Open opens the item's Envato page in a new tab and marks the row Opened (kept
  in `.envato-slots/`, so a reload keeps it). Downloaded means a file with the item code is in the watched folder;
  In place means the helper swapped it in. There is no way to move a row on by hand.
- The license project name Envato asks for sits at the top (default: the site's `package.json` name made readable,
  else the folder name) with Copy and an edit pencil. It is saved in the slot file as `license_project`.
- Open next opens one Ready row per click. Open all opens every Ready row; if the browser blocks the extra tabs the
  list explains how to allow pop-ups and the blocked rows stay Ready.
- `slots.py swap --watch` swaps each download in as it lands, and `slots.py serve --watch` does the same while the
  License tab is open (off unless asked, so the helper never copies from Downloads unattended). Files still
  downloading, empty or growing are left alone; no match or several matches leave the slot alone and say so.
  `serve` also takes `--from`, `--to` and `--resize`. `slots.py project` shows or sets the project name.
- A row with no file a minute after Opened (or with several matches) offers Choose file: pick the downloaded image
  and the helper installs it like `swap --slot ID --file PATH`. Images only (unzip a zip first).
- Once a row is in place the slot on the page shows the licensed file; if the page cannot load it the row says the
  site will show it after a restart or reload.
- Unverified with a paid account: that Envato's downloaded file names contain the item code, and that Envato asks
  for a project name at download.

### Added: a side panel that pushes the page (#85, #88)

- The slots pill at the bottom left is gone. A slim tab on the left edge of the page shows the slot count, how
  many locked slots still need licensing and the Claude connection dot. It opens a 360 px drawer with three
  tabs: Slots (every slot with its picture and crop, where it sits, its state and how many candidates it has;
  click a row to scroll to the slot and open its strip beside the drawer, with the row highlighted while the
  strip is open), Activity (the request log, with "Claude searched: ...") and License (the list above, with
  the number still to license on the tab).
- The drawer pushes the page: the page's left edge moves with the drawer on every frame, so it never covers
  the page or re-centres it afterwards. Fixed and sticky headers and other fixed elements on the left move
  with the page, the layout gets 360 px narrower instead of shifting off screen, and the page's scroll
  position stays. Closing (or `asp-teardown`) puts everything back.
- Escape closes the panel, arrow keys move between the tabs, and focus goes into the panel and back to the tab on
  the edge. Opening takes about 280 ms and closing 240 ms, and ends with no step after the motion stops;
  reduced motion makes it instant. On a phone the panel is a bottom sheet that does not push the page.

### Added: searches that follow the site's style (#84, #87)

- A slot file can carry a style note: an aim in a few words and a list of words to avoid. Claude asks for one
  (or proposes one from the site) when it sets a site up. `slots.py style` sets and shows it, and a note of the
  wrong shape is refused.
- `slots.py fill` drops results whose title holds a word to avoid and says how many it dropped (`--keep-avoided`
  keeps them).
- The site's palette becomes Envato's colour filter, used on one search per request.
- `slots.py context` (and every request Claude receives) gives the style, the colours, the right search tool for
  photo, illustration, video or 3D, the neighbouring slots in the same section, the words from locked or
  accepted choices to reuse, and the words from candidates the person passed to skip.
- A new search guide shows how to turn an abstract brief into a scene a camera can capture, and the limits of
  Envato search. Claude never looks at the images, so a look is matched from titles and choices only.

### Added: find options for any image, and a live link to Claude (#81, #82)

- Any image or CSS background image that is not a slot gets a "Find options" chip on hover in
  development. It opens a compact strip: say what the image should show, choose Photo, Video cover or
  Illustration, and Send. Claude creates the slot and marks the image in the site's code.
- In a slot's Images drawer, once every fetched candidate is shown, the More tile becomes "Find more".
- Requests go to the local helper and wake a Claude session listening with `slots.py wait`, which answers
  with `slots.py done` or `fail`. The strip shows Sent, Searching and N added, can cancel, and shows
  "Claude searched: <query>". A "N new" badge, a connection dot and an activity log (now in the side
  panel) follow along. With no listener, Send copies a plain request instead.
- The helper keeps requests in `.envato-slots/` (private folder and files), takes them only from the
  named development origin, and gives the listener endpoints a token.
- `slots.py add` takes `--selector` and `--page` to record where a slot came from.
- Find options works without a mouse. In development an image that is not a slot can be reached with Tab
  (an image already inside a link or button keeps its own focus, and Tab goes on to the chip), shows the
  chip and a focus ring, opens with Enter or Space, and Escape closes it and puts the focus back. On touch,
  the first tap on an image shows the chip and a second tap opens Find options (an image inside a link only
  opens from the chip, so the link still works).
- A new slot is named from the nearest heading above the image, else its alt text, never "div", and
  never a name another slot or an open request already has. Claude is given the name as `suggest`.
- The strip always sits below the image: the page scrolls so the whole image and strip are visible (or,
  for an image taller than the window, the strip's bottom is 16 px above the window's bottom), and again
  whenever a drawer opens or grows.

### Fixed

- Lock now freezes the image's position and look as well as the choice of image. The overlay disables
  every control and the helper refuses changes to a locked or accepted slot (unless the request unlocks it).
- A new slot named from a heading with an apostrophe no longer gets a stray hyphen ("wasn't" gives `wasnt`,
  not `wasn-t`), and the hint under the license project name lines up with the box above it (#96, #97).
- A long slot name now ends on a whole word ("Asset managers and investment firms" gives
  `asset-managers-and-investment`), and the search guide says that illustrations have no colour filter, so
  colour goes in the search words (#99, #100).

## 0.11.0 (2026-12-14)

This release adds a second way to use Envato's search: asset slots, which put the previews straight
into a page you are building so you choose them in place. It also fixes an empty box in the gallery.

### Added: asset slots (#78)

- A new skill, `asset-slots`. Claude fills each image spot on a page under construction (a "slot")
  with Envato candidates, and you choose in the page itself, in the development server only.
- Click a slot for a strip of tools under the image: step through the candidates (More shows the
  next six), set the focal point and zoom, and treat the image with CSS only (black and white,
  colour, tint or two-colour duotone, a text scrim at any angle, opacity, blur, vignette, corner
  radius). Compare shows the original; Lock keeps your choice.
- The Envato button opens the item so you can license and download it there. `slots.py swap` then
  finds your download by its Envato item code, puts it in the slot and keeps your crop and look.
- `slots.py check` fails a production build while any slot still shows a preview, so watermarked
  previews never reach a live site. Previews are only linked from Envato, never copied.
- See `skills/asset-slots/SKILL.md` and the README.

### Fixed

- The gallery's picks bar no longer shows an empty text box on every page. The box only appears
  when there is text to copy (#75).

## 0.10.0 (2026-12-13)

This release brings the tool into line with Envato's terms, as far as we can tell from reading
them, and adds every asset type, boards, picks, and tools for choosing. Envato's terms here means
the User Terms, the Fair Use Policy and the Acceptable Use Policy. There are two breaking changes
(#54, #55): the rename and linked previews. Reinstall under the new name, as below.

### Breaking: the plugin is renamed to `stock-asset-gallery`

- The terms do not allow "Envato" or "Envato Elements" as a trade name without written consent, so
  the plugin, marketplace and skill are now `stock-asset-gallery`, and the command is
  `/stock-asset-gallery:asset-search` (was `/envato-search-gallery:envato-search`).
- An installed copy does not update across the rename. Remove the old one and install the new one:

  ```bash
  claude plugin uninstall envato-search-gallery@envato-search-gallery
  claude plugin marketplace remove envato-search-gallery
  claude plugin marketplace add jason-armstrong-72/stock-asset-gallery
  claude plugin install stock-asset-gallery@stock-asset-gallery
  ```

- Galleries are written to `~/.cache/stock-asset-gallery` (was `~/.cache/envato-gallery`), and the
  port setting is `STOCK_ASSET_GALLERY_PORT` (was `ENVATO_GALLERY_PORT`). The old setting is no
  longer read. Update any allowlist entry that names the old plugin path.
- Page titles start "Asset search:" (was "Envato results:").

### Breaking: previews are linked, not downloaded

- The builder no longer downloads previews and embeds copies of them. The page links to each signed
  preview and your browser loads it, so the scripts make no request to Envato and no preview is
  stored on your machine.
- A page now needs a network connection to show its images, and a preview stops loading if Envato
  expires its link. The page then shows "Preview did not load"; search again.
- Images are requested with no referrer.
- An `img` with no signature, or one that is not `https`, is skipped with a reason.
- The first build deletes the pages that earlier versions left in `~/.cache/envato-gallery`, since
  they hold copies of previews. Other files there are left alone.

### New: every asset type, and boards

- The gallery shows every asset type Envato's MCP server searches. Video covers keep their 16:9
  shape and template, font and 3D covers their 3:2 shape. Music and sound effects, which have no
  preview, are a list of titles with a "Listen on Envato" link (#58).
- A board puts several searches on one page, a section each, from a brief. The skill has a
  "Brief to board" section: at most 6 slots, one search per slot, 60 results in all (#58).
- The builder reads the search tool's output as it came back (the `mcp` key), so the agent no
  longer copies titles and signed links by hand. A hand-written `results` list still works.
- A page holds at most 60 results, and an item found twice shows once.
- The enlarged view skips a preview that failed to load (#57).

### New: pick and send

- Every card and list row has a Pick toggle, and a bar that stays in view counts the picks. Send
  picks hands the shortlist to the local server, and the agent reads it with `scripts/picks.py`
  and replies with the Envato links. Picks are remembered in the browser after a reload (#60).
- The server accepts picks only from its own pages on this machine, only for pages the builder
  made, and only Envato item links. Picks files older than 7 days are pruned, like the pages.
- A page opened as a file, with no server, copies the picks for pasting into the chat instead.

### New: judge and export

- Frame lays a 16:9, 4:5, 1:1 or 9:16 frame over every preview, showing the whole preview with a
  light veil outside the frame. The preview is unchanged and its watermark stays visible (#62).
- Compare shows two to four picked images side by side.
- Copy links and Download CSV take the picks away as Envato links. A CSV cell that starts like a
  formula is quoted so a spreadsheet does not run it.
- No colour sorting or duplicate hiding: both would read the previews' pixels, which Envato's
  terms forbid.

### New: refine and keep

- Next page on each section, More like this in the enlarged view, and the filter values in the
  filters panel each copy a ready request for the agent. The page never searches; the agent runs
  the search through Envato's MCP tools and rebuilds the page from its saved input (#67).
- Each build saves its input beside the page, in `inputs/`, so a request can add to it.
- A board can carry a `project` name, shown on the page and at the start of its file name, and
  `keep`, so the 7-day clean-up skips it, its picks and its input. `gallery_server.py list` lists
  the pages with their age and whether each is kept or has picks.

### Security

- The local server answers only requests addressed to `localhost` or `127.0.0.1`. Before, a
  website using DNS rebinding could read the pages, saved inputs and picks (#69).
- It serves only pages the builder made and its own state file. The `inputs/` and `picks/`
  folders and folder listings are no longer served.
- Every response carries a Content-Security-Policy (images only from Envato's image host, the page may connect only to this server, and
  only VS Code's own panels may frame it, so its side panel still works), `X-Content-Type-Options: nosniff`,
  `Referrer-Policy: no-referrer` and `Cache-Control: no-store`.
- A copied refine request never carries an item's title or author, and every value in it is
  flattened to one short line, so a crafted Envato title cannot pose as an instruction in your own
  chat message. The skill says to show anything extra in a pasted request to you and ask.
- Previews must come from Envato's image host and "View on Envato" links must be Envato item
  links. A board section's asset type must be a known type (one could inject HTML before).
- Inline data escapes `<`, `>` and `&`, so a title such as `<!--<script>` cannot blank the page.
- A local `img` is read only from the skill's `references/offline-images/`, never any other file.
- Links are printed as `http://127.0.0.1:<port>`, which no other local program can answer first.
  The browser keeps picks and the light or dark choice per address, so ones saved under the old
  `localhost` links start fresh once.
- The gallery folder is private (0700, files 0600), a symlinked `picks/` or `inputs/` folder is
  never followed, `stop` only stops a verified gallery server, theme logo paths must stay in their
  folder, printed titles lose control characters, and a new search never overwrites another page.

### Fixes

- The gallery follows JA Brand: it reads `~/.claude/skills/ja-brand-design-system` by default. The old
  default folder had been renamed, so every build fell back to the bundled copy (#53). JA Brand has no
  logo, so pages built with it show none.
- A browser test drives the page through agent-browser, when installed: picking, picks kept after a
  reload, Send picks, the copy box on a file page, frames and compare (#66). It found that the
  offline example's `example.com` links could no longer be picked; they are now placeholder
  `elements.envato.com` links.
- The line under a page's heading puts a middle dot between its statements, so "sorted by popular"
  and "filters: ..." no longer read as one phrase on a wide screen (#50).
- The bundled copy in `themes/ja/` is JA Brand 0.4.1 (was the older JA 5.6.0 with its logo), so a page
  looks the same with or without the skill. The test suite now fails when the installed skill is ahead
  of the bundled copy (#51).

### Terms

- The skill has a "Keeping to Envato's terms" section: search only through the MCP tools, never save
  or reuse a preview, never give one to an AI model, 60 results at most for one request, no sweeps,
  no stored datasets.
- The terms section now covers the Fair Use Policy, the Acceptable Use Policy and the Envato
  Elements License as well as the User Terms (#56).
- The README has an "Envato's terms" section setting out what the terms restrict and what the tool
  does about each point.
- The page footer says previews are for choosing only.

## 0.9.7 (2026-11-11)

### Bundled theme

- The bundled copy of the JA design system in `themes/ja/` is updated from 5.4.0 to 5.6.0. The accent
  is mint green: `#13be77` in light (was Forest `#0d8a4b`) and `#30cf8c` in dark (was `#34d399`), with
  the logo mark to match. The gallery uses this copy only when the JA skill isn't installed.

## 0.9.6 (2026-11-10)

### Bundled theme

- The bundled copy of the JA design system in `themes/ja/` is updated from 3.1.1 to 5.4.0
  (design-system-creator 0.20.1). Labels and eyebrows are 12px on a laptop and 14px on a phone
  (were 11px and 13px), and small type is heavier (400, was 300 or 200). The gallery uses this copy
  only when the JA skill isn't installed; with the skill installed it already takes JA from the
  skill, so a JA release needs no change here (#48).

## 0.9.5 (2026-10-14)

### Bundled theme

- The bundled copy of the JA design system in `themes/ja/` is updated from 3.0.0 to 3.1.1
  (design-system-creator 0.13.0). The light, dark and system switch now uses the Hairline style: a
  light box with a soft fill on the chosen option. The theme also adds a Merged
  mark colour. The gallery uses this copy only when the JA skill isn't installed (#46).

## 0.9.4 (2026-10-04)

### Fixes

- Gallery pages load the JA body font again. Since the JA skill moved to schema 4, pages loaded only
  the mono font, and body text fell back to Helvetica Neue. The gallery now links the heading, body
  and mono fonts the theme has, and still reads a schema 3 theme's `sans` font (#42, #43).

### Bundled theme

- The bundled copy of the JA design system in `themes/ja/` is updated from 2.1.0 to 3.0.0
  (design-system-creator 0.11.0). It now has schema 4 fonts, keeps the switch visible in forced
  colours, and drops the `--font` and `--mono` aliases. The gallery uses this copy only when the
  JA skill isn't installed (#41, #43).

## 0.9.3 (2026-10-02)

### Bundled theme

- The bundled copy of the JA design system in `themes/ja/` is updated to JA 2.1.0
  (design-system-creator 0.10.0) (#40).

## 0.9.2 (2026-10-01)

### Bundled theme

- The bundled copy of the JA design system in `themes/ja/` is refreshed from the design-system-creator
  0.9.0 export. The only change is `aria-invalid` styling, which the gallery doesn't use, so pages
  look the same (#38).

## 0.9.1 (2026-10-01)

### Gallery

- The results line and the footer use the JA skill's `ds-muted` style. The counts in the results
  line ("4 results") are now muted like the rest of the line instead of full-strength. The gallery
  no longer has any CSS of its own beyond the JA recipe's body rules (#37).

### Bundled theme

- The bundled copy of the JA design system is refreshed from the design-system-creator 0.8.1
  export (#37).

## 0.9.0 (2026-10-01)

### Gallery

- Breaking: the gallery is rebuilt on the JA design system skill. Every page inlines `tokens.css`
  and `components.css` from the installed `jason-armstrong-design-system` skill, or from the folder
  in `$JA_SKILL`. If the skill isn't installed, it uses a bundled copy of those files in
  `themes/ja/`. The build prints which one it used (#36).
- Breaking: the `--theme` option, the `jason-armstrong.json` theme copy, the layout file and the
  gallery's own CSS and variables are removed. The page is made of JA components only (#36).
- Fonts are now linked the way JA links them instead of embedded, so a page drops from about 193 KB
  to 59 KB. A page opened offline uses system fonts (#36).
- What looks different: JA's page padding, the theme switch sits in the header, filters are an
  accordion of chips, bylines use uppercase label type, buttons have no arrows, and the lightbox
  follows the light or dark mode with a backdrop the page faintly shows through (#36).
- The saved light or dark choice is now stored under a new key, so a saved choice resets once (#36).

### Theme sync

- `check_theme_sync.py` now compares the bundled JA files with the live skill file by file, and
  `--update` refreshes them (#36).

## 0.8.2 (2026-10-01)

### Bundled theme

- The bundled theme copy is refreshed to JA 2.0.1. The only change is a description, so pages look
  the same (#34).

## 0.8.1 (2026-10-01)

### Gallery

- A page writes only the colour variables it reads, so `--accent`, `--error` and `--warning` are no
  longer in the built page. Colours on the page are unchanged (#32).

### Docs

- The themes README separates error and warning, and notes that the page uses neither (#32).

## 0.8.0 (2026-10-01)

### Gallery

- A page writes only the type and spacing variables it reads, and the small-screen type rule only
  for the roles it uses (#29).
- The builder can read a local image (a path relative to the input file, or a `file://` link). An
  offline test input with placeholder images is added, and `example-input.json` no longer crashes
  the builder (#29).

### Local server

- Old pages are also pruned when the gallery server starts, not only on each build. Pruning removes
  only pages the builder made, so other files in the gallery folder are left alone (#28, #31).

### Theme sync

- `check_theme_sync.py` also compares the logo files with the master's, and `--update` copies them
  (#28).

## 0.7.0 (2026-10-01)

### Bundled theme

- Breaking: the bundled theme copy is updated to JA 2.0.0, and the builder now reads only schema 3
  themes. A schema 2 theme stops the build with a message (#25).
- The gallery's own values that schema 3 took out of the brand theme (the button arrow, three type
  roles, 17 spacing entries and the lightbox backdrop) move into a new
  `themes/jason-armstrong.layout.json`, which the builder merges beside the theme. Pages look the
  same (#25).

## 0.6.2 (2026-10-01)

### Bundled theme

- The bundled theme copy is refreshed to JA 1.4.0. The warning colour is now deep amber (#24).

## 0.6.1 (2026-09-30)

### Gallery

- The phone type sizes also apply on a phone held sideways (#23).
- Phones held sideways no longer enlarge some text blocks by themselves, such as the filter heading
  and the footer note (#23).

## 0.6.0 (2026-09-30)

### Gallery

- Type is larger on phones: on screens up to 600px wide, small type grows by 2px and the largest
  type comes down to 48px (#21).
- The filter toggles draw their own open and closed arrow, which was missing on touch screens (#21).
- Hover styles apply only on devices that can hover, so a tapped filter toggle no longer keeps its
  hover colour on a touch screen (#21).
- The gallery title takes the theme's size at every width, 64px on desktop and 48px on a small
  screen, and shrinks only when a single word is too wide for the line (#21).

### Bundled theme

- The bundled theme copy is refreshed to JA 1.3.0 (#21).

## 0.5.1 (2026-09-30)

This version was set on a branch and never released by itself. Its change reached `main` with
0.6.0 (#21).

## 0.5.0 (2026-09-30)

### Bundled theme

- Breaking: the bundled theme `archetype` becomes `jason-armstrong`, a copy of the master theme in
  the `jason-armstrong-design-system` skill. The builder reads only schema version 2 themes and stops
  with a message on any other (#17).
- The placeholder brand mark shows above the eyebrow, with its dark-mode file in dark mode (#17).
- Error and warning in light mode are `#f4503b`, and the lightbox colours come from the theme (#17).

### Theme sync

- New `scripts/check_theme_sync.py` says whether the bundled copy is in step with the master, and
  `--update` refreshes it. The builder prints one warning line when the copy is behind (#17).

### Removed

- The hand-built tuner page is removed. The design-system-creator plugin replaces it (#17).
- Stale wording from the coral accent is removed from the theme (#16).

## 0.4.0 (2026-09-30)

### Gallery

- The gallery's look is read from a theme file, `archetype.json`, instead of being written into the
  builder: colour in light and dark, type, spacing, corners and fonts. The old look is kept only at
  the git tag `classic-look` (#13).
- New `--theme NAME|PATH` option picks another theme file (#13).
- Fonts are embedded in the page, including the latin-extended subsets for accented characters, so
  it needs no network (#13).
- Breaking: the accent changes from coral to Forest green, and coral stays as separate error and
  warning colours. The colour tokens are renamed (`coral` and `coraltext` become `accent` and
  `accenttext`) and the builder requires the new ones (#13).
- A theme can set a brand logo, embedded in the page, above the title or top left (#13).
- A Light, Dark and System switch. System is the default and the choice is remembered (#13).

### Local server

- The gallery server tries port 47615 first, so links and the saved light or dark choice survive a
  restart. `ENVATO_GALLERY_PORT` overrides it (#15).

### Fixes

- The lightbox close, previous and next buttons sit where they should. The close button was in the
  middle of the photo (#13).

### Docs

- The Archetype theme is added in `themes/`, with the tuner page it was designed on and its
  accessibility audit (#11, #12).

## 0.3.1 (2026-09-30)

### Fixes

- `SKILL.md` names the `results` key the input file needs, so an agent no longer writes `items` and
  only learns from the script error (#8).

### Docs

- The README describes the local server's lifecycle, what leaves the machine, and how updates are
  applied (#9).

## 0.3.0 (2026-09-30)

### Gallery

- Galleries are served from a shared, localhost-only server instead of opening a `file://` page. The
  server is reused across sessions and exits after an hour with no requests, and has `status` and
  `stop` commands. No browser opens unless you pass `--open`. Galleries older than 7 days are
  deleted (#6).

### Docs

- The README covers installing in other environments, the `/envato-search-gallery:envato-search`
  command, and asking for the skill by name (#2, #4).
- `plugin.json` gains homepage, repository and licence links (#5).

## 0.2.0 (2026-09-30)

### Fixes

- A shorter skill description, so the skill starts on its own in a real session (#3).

### Gallery

- New `envato-search` command to run the skill explicitly (#3).
- The script prints a clickable link to the gallery (#3).

## 0.1.0 (2026-09-30)

- First release: the envato-search-gallery skill, its gallery builder, and the filter reference for
  each asset type (#1).
