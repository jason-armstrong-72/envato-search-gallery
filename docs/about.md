# About stock-asset-gallery

The plugin's whole story in one place: what it is, why it exists, every feature, what it does that
Envato's own site does not, how it keeps to Envato's terms, how it was built, and what it cannot do.
The last section holds short copy ready to use elsewhere.

Status as of 14 December 2026: version 0.11.0 released. Features marked **(in progress)** are being
built and are not in a release yet.

## In one line

A Claude Code plugin that brings Envato stock search into the work you are doing with Claude: a
visual gallery for choosing assets, and "asset slots" that put Envato previews straight into a page
you are building, so you choose images in place and swap in the licensed files later.

## Why it exists

Envato's MCP server lets an AI assistant search the Elements catalogue, but it returns a list of
links, and in a terminal you cannot see the pictures. The first version of this plugin fixed that: it
turned a search into a page of previews.

Using it showed the harder truth. For a single search where you already know what you want,
Envato's own website is as fast or faster. The plugin earns its place only where Claude knows
something the website does not: the brief, the page being built, the words around an image, the
choices you have already made. So the plugin grew in that direction. The gallery became a way to
handle a brief that needs several kinds of asset at once, and asset slots moved the choosing into
the page itself.

## The two tools

### 1. The gallery (`skills/stock-asset-gallery`)

Claude runs Envato searches and builds one HTML page of previews, served on a local address.

- **Every asset type Envato's search tool covers:** photos, graphics, templates, fonts, 3D, add-ons
  as image cards; stock video and video templates with their 16:9 cover; music and sound effects as
  a list (Envato gives no audio preview to the tool).
- **Boards from a brief:** "a hero photo, some b-roll and a calm track for a pharmacy launch"
  becomes one page with a section per need, each its own search.
- **Pick and send:** pick what you like, and Send picks hands the shortlist back to Claude with the
  Envato links.
- **Judge and export:** a crop frame (16:9, 4:5, 1:1, 9:16) over every preview, side-by-side
  Compare for two to four picks, Copy links and Download CSV (links only, never images).
- **Refine without retyping:** Next page, More like this and filter values each copy a ready
  request for the chat.
- **Keep a board** for a project; everything else cleans itself up after 7 days.

### 2. Asset slots (`skills/asset-slots`)

A slot is a place on a page under construction that wants a stock image. Claude fills it with real
Envato candidates and you choose in the page, in the development server only.

- **A strip of tools under the image:** step through candidates (with More), Position (drag a
  focus point, zoom, fill or fit, flip, corner radius), Colour (black and white, saturation,
  brightness, contrast, warmth, a tint or a true two-colour duotone in the site's own colours), Scrim
  (a gradient for text at any angle, with strength and reach), Effects (opacity, blur, vignette),
  Compare (see the original), Lock, and a small Envato button. All of it is CSS: the image file is
  never edited.
- **What you set is what ships:** each slot saves its crop and "look". When the licensed file goes
  in, the live site renders it with the same settings.
- **Accept, license, swap:** the Envato button opens the exact item to license and download.
  `slots.py swap` finds the download by its Envato item code (inside a zip too), copies it into the
  project and marks the slot licensed, asking rather than guessing when unsure.
- **A build that cannot ship a watermark:** `slots.py check` fails the production build while any
  slot still shows a preview, and the controls only exist in development.
- **Lock means lock:** a locked slot freezes the image, crop and look, on the page and in the local
  helper, until you unlock it.
- **Find options for any image** (in progress, PR #82): click any image on the page, say what it
  should show, and it becomes a slot.
- **A live link to Claude** (in progress, PR #82): requests from the page reach your open Claude
  session directly. Claude reads your brief and the text around the image, runs the searches, fills
  the slot and reports what it searched, with no copying and pasting.
- **A side panel** (issue #85): a drawer on the left edge that pushes the page aside, with tabs
  for every slot, the activity log and licensing. On a phone
  it is a bottom sheet.
- **License everything in one pass** (issue #83): a License tab with one row per locked image, the
  project name to copy, Open next or Open all, and downloads that swap themselves in as they land
  (with `serve --watch`, while the tab is open). Rows only move on real events: Opened when you press
  Open, Downloaded when a file with the item code appears, In place once it is swapped in. Choose file
  is the manual fallback. Assumption not yet verified with a paid account: Envato's downloaded file
  names contain the item code (otherwise the name slug, then Choose file) and Envato asks for a
  project name at download.
- **Smarter searches** (in progress): a style note per project (what to aim for and avoid), the
  site's colours as a filter, learning from the images you lock, matching a row of images, and
  illustrations for concept images.

## What it does beyond Envato's own site

| | Envato's website | This plugin |
| --- | --- | --- |
| Writing the search | You write every search | Claude turns a brief and the page around the image into searches, several wordings at once |
| Several kinds of asset | One search per tab | One brief, one board, every asset type |
| Judging an image | In a grid of thumbnails | In the real layout, at the real size, next to the real copy |
| Cropping and treatment | Not part of choosing | Focus point, zoom, colour, duotone, scrim, saved with the choice |
| Matching a set | By eye, search by search | Uses what you locked nearby to steer the next searches (in progress) |
| After licensing | Download, then place by hand | Swap finds each file by item code and puts it in place with your settings |
| Safety before launch | Nothing checks | The build fails while any watermarked preview remains |
| Record of what was used | Your licence history | Each slot records the item, its link and when it was licensed |

Where Envato's site is better, and stays better:

- Hearing music and sound effects, and playing video previews.
- Browsing freely, "similar items", collections shared with a team, and its own AI search.
- One quick search when you already know what you want.
- Downloading and licensing, which always happen there.

## Keeping to Envato's terms

The plugin was reworked in version 0.10.0 after reading Envato's User Terms, Fair Use Policy,
Acceptable Use Policy and Elements licence. The rules that shaped it:

- **Name:** it was `envato-search-gallery`. The terms do not allow Envato's name as a trade name, so
  it became `stock-asset-gallery`, with Envato named only to say what is searched.
- **Previews:** watermarked previews are for choosing only. They are loaded straight from Envato,
  never downloaded, copied, uploaded or optimised, and never reach a live site.
- **No automation of licensing:** the tool never downloads or licenses. It opens the right page, and
  the person does the rest.
- **No AI analysis of the images:** the Acceptable Use Policy bans using Envato's assets to develop
  or enhance AI, so Claude chooses searches from words and titles and never looks at the pictures.
  Your eye does the choosing.
- **Unofficial:** not affiliated with or endorsed by Envato, and it says so.

## How it works

- **Python standard library only:** scripts build the gallery page and run a small helper on
  `127.0.0.1` that serves pages and saves choices. No accounts, no services, nothing to install
  beyond the plugin.
- **The slot file:** `envato-slots.json` in the project holds every slot: candidates, choice, crop,
  look, state (draft, locked, accepted, licensed) and the licensed file.
- **The page controls:** one script, loaded only in development, adds the strip and panel to any
  site, whatever it is built with.
- **Claude's side** (in progress): Claude keeps a listener running; a request from the page wakes
  it, it searches Envato through its connector, updates the slot file and reports back.
- **Security:** the helper answers only the development site, checks every request's origin and
  size, keeps its files private to the user, and treats anything typed on the page as a description,
  never as instructions to Claude.

## How it was built

- **Timeline:** first commit 30 September 2026; version 0.11.0 on 13 December 2026; 110 commits and
  51 merged pull requests on `main` by then, every change through a pull request.
- **Built with Claude Code,** directed by Jason: Claude wrote the code, tests and documents; Jason
  set the direction, chose between designs and tested.
- **Reviewed like a product:** four parallel reviews of the gallery (desktop layout, phone, the
  task step by step, look and accessibility) found 19 problems, including an empty box that showed
  on every page and Pick being the weakest control.
- **Designed by mockup:** three designs for the gallery; three, then two refinements, for the slot
  panel; four for the side panel. Each was a working HTML mockup, checked at desktop and phone sizes.
- **Motion held to one rule:** every open and close eases all the way to its end with no jump,
  checked by measuring the animated size on every frame.
- **Tested:** 139 tests on the release, 177 with the live link, including browser tests that drive
  the page.
- **Tested on a real site:** a private copy of a company website, where real Envato searches filled
  real slots from requests typed on the page.

## Honest limits

- Claude never sees the images, so "match this style" works from titles and your choices, not from
  looking.
- Envato's photo search takes only keywords and three filters (orientation, colour, number of
  people). Photographer names in a search are ignored, and abstract words pull literal results
  ("secure" returns security guards), which is why the concept guide exists.
- No audio or video playback in the plugin.
- Licensing and downloading stay manual, by design.
- The page controls work in development on your own machine, not on a phone or a live site.
- Not yet tested against a real paid download: the swap assumes Envato's file names carry the item
  code, and falls back to asking.

## Ready-to-use copy

Written in Jason's voice for reuse. Facts come from this document; edit freely.

### One line

A Claude Code plugin that puts Envato stock images into the page you're building, so you choose
them in place and swap in the licensed files later.

### Website project entry

I built a plugin for Claude Code that brings Envato stock search into the work itself. It started
as a gallery of search results and became something more useful: Claude fills each image spot on a
page under construction with real Envato options, and I choose, crop and adjust them in the actual
layout. When I've licensed the images on Envato, the files drop into place with the same settings,
and the site won't build while a watermarked preview is still on it. It keeps to Envato's terms (no
automated downloads, and the AI never looks at the images). So far it's the most practical use I've
found for an AI assistant in choosing images: it writes the searches, I make the choices.

### CV bullets

- Designed and directed a Claude Code plugin for Envato stock search, from search gallery to
  in-page image choosing, built with Claude across 50+ pull requests (Sep to Dec 2026).
- Reworked it against Envato's terms: new name, no copied previews, no automated licensing, no AI
  analysis of images.
- Ran structured UX reviews and design rounds with working HTML mockups, desktop first.
- Added a build check that stops any watermarked preview reaching a live site.

### Article angle and outline

Angle: where an AI assistant helps with stock imagery and where it doesn't. My experience so far is
that it doesn't beat Envato at searching, but it does know the page, the brief and what you've
already chosen.

1. The first version: a gallery, and the honest finding that Envato's own site was faster.
2. The turn: what Claude knows that a search box doesn't.
3. Choosing images in the real layout, and what changed in how I pick.
4. Keeping to Envato's terms, and why the AI never looks at the pictures.
5. What I don't know yet: whether this scales to a whole site, and how far "match this style" can go
   on words alone.
