# About stock-asset-gallery

The plugin's whole story in one place: what it is, why it exists, every feature, what it does that
Envato's own site does not, how it keeps to Envato's terms, what was left out because of them, how it
was built, and what it cannot do. The last section holds short copy ready to use elsewhere.

Status as of 16 December 2026: version 0.14.0 released. Unofficial: not affiliated with or endorsed by
Envato.

## In one line

A Claude Code plugin that brings Envato stock search into the work you are doing with Claude: a
visual gallery for choosing assets, and "asset slots" that put Envato previews straight into a page
you are building, so you choose, crop and treat images in place and swap in the licensed files later.

## Why it exists

It started as an experiment during a web design project. The aim was to stay in the website being
built rather than leave it: see candidate images in place, and once happy, click straight through to
the item on Envato to license it.

Envato's MCP server lets an AI assistant search the Elements catalogue, but it returns a list of
links, and in a terminal you cannot see the pictures. The first version fixed that: a quick catalogue
of previews, each linking to Envato.

Using it showed the harder truth. For a single search where you already know what you want,
Envato's own website is as fast or faster. The plugin earns its place only where Claude knows
something the website does not: the brief, the page being built, the words around an image, the
choices you have already made. So the second version moved the choosing into the page itself: place
images in situ, crop, shift, mask and treat them to see how they really look, and keep one visual
style across the images of a site.

Then it went a step past what Envato offers. Claude may not look at Envato's previews, but it may look
at your own images. So a style can hold one of your own images as its reference, an image you upload
or one already on your site. Claude reads it once, writes the words a stock library would tag that
look with, and puts up to three of them into every search for that style. Research on open-licence
images showed this brings back more images in the same style, so 0.14.0 made it part of the tool.

## The two tools

### 1. The gallery (`skills/stock-asset-gallery`)

Claude runs Envato searches and builds one HTML page of previews, served on a local address.

- **Asset types:** photos, graphics, templates, fonts and add-ons as image cards; stock video and
  video templates with their 16:9 cover; music and sound effects as a list (Envato gives no audio
  preview to the tool). 3D is not searched: Envato's 3D search returns model files, not images.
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

- **Find options on any image:** hover any image on the page, say what it should show, and it becomes
  a slot. The request reaches your open Claude session directly; Claude reads your brief and the
  text around the image, runs the searches, fills the slot and reports what it searched. The strip
  shows Sent, Searching, then how many were added.
- **A strip of tools under the image:** step through candidates, Position (drag a focus point, zoom,
  fill or fit, flip, corner radius), Colour (black and white, saturation, brightness, contrast,
  warmth, a tint or a true two-colour duotone in the site's own colours), Scrim (a gradient for text
  at any angle, with strength and reach), Effects (opacity, blur, vignette), Compare (see the
  original), Lock, and a small Envato button. All of it is CSS: the image file is never edited.
- **A shortlist you curate:** the Images drawer shows every fetched candidate. Keep the ones that
  fit, "Clear the rest", Undo and Restore all, even after a reload. A removed image never returns in
  a later search for that image. Each thumbnail says why it ranked ("Same author", "Matches style").
  Claude reads what you kept and removed when it searches again.
- **A Search tool for each image:** choose Photo, Illustration or Infographic, write the brief (up
  to 600 characters, never cut short), choose a style, and see the exact words Claude will search
  with, the style's words marked, against Envato's 60-character limit. Criteria pills, a sort, Search
  again, "Find more like the N kept", and a history of past searches.
- **Named styles for a site:** any number of styles, each for one kind of image, with a medium,
  words, words to avoid, filters and a sort, and one default per kind. Presets: flat vector,
  isometric, line art, 3D look, candid photo, studio photo, flat infographic. The Styles tab lists,
  creates, edits and assigns them; click page images to put them in a style. A style in use can be
  removed: its images move to the default, and locked or licensed ones stop the removal.
- **Match the images you already have:** a style can hold one of your own images as its reference
  (uploaded, or taken from your own site, never an Envato preview). Claude opens that one file once,
  saves up to six style words (medium, technique, era, finish), and the first wording of every search
  for that style uses the best three. When a search with those words comes back thin, it is sent again
  with one word, then none, and the fuller page is kept. Words that repeat the brief or do not fit
  Envato's 60 characters are left out.
- **A side panel** that pushes the page aside, with tabs for Slots, Activity, License and Styles. On
  a phone it is a bottom sheet, the tool row moves Compare and Lock into a More menu, and each slider's
  value sits under its label.
- **License everything in one pass:** the License tab has one row per locked image, the project name
  to copy, Open next and Open all, and downloads that swap themselves in as they land (with
  `serve --watch`). Rows move only on real events: Opened, Downloaded, In place. Choose file is the
  manual fallback.
- **What you set is what ships:** each slot saves its crop and look. When the licensed file goes in,
  `slots.py swap` finds it by its Envato item code (inside a zip too), copies it into the project
  and marks the slot licensed, and the live site renders it with the same settings.
- **A build that cannot ship a watermark:** `slots.py check` fails the production build while any
  slot still shows a preview, and the controls only exist in development.
- **Lock means lock:** a locked image freezes its image, crop, look and search until you unlock it.

## What it does beyond Envato's own site

| | Envato's website | This plugin |
| --- | --- | --- |
| Writing the search | You write every search | Claude turns a brief and the page around the image into searches, several wordings at once |
| Several kinds of asset | One search per tab | One brief, one board, every asset type |
| Judging an image | In a grid of thumbnails | In the real layout, at the real size, next to the real copy |
| Cropping and treatment | Not part of choosing | Focus point, zoom, colour, duotone, scrim, saved with the choice |
| Keeping a set consistent | By eye, search by search | Named styles put the same style words and filters into every search |
| Matching your existing images | "Similar items" from one of its own items | Claude reads one of your own images once and searches with up to three of its style words |
| Narrowing down | Favourites and collections | A kept and removed shortlist per image; removed items never return |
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
Acceptable Use Policy, Elements licence and licence FAQ. This is a reading of them, not legal advice,
and Envato has not reviewed the plugin. The rules that shaped it:

- **Name:** it was `envato-search-gallery`. The terms do not allow Envato's name as a trade name, so
  it became `stock-asset-gallery`, with Envato named only to say what is searched.
- **Previews:** watermarked previews are for choosing only. They are loaded straight from Envato,
  never downloaded, copied, uploaded or optimised, and never reach a live site.
- **No scripts reaching Envato:** searches go only through Envato's own MCP server, called by Claude
  in the conversation. No script in the plugin contacts Envato, and the page never searches by itself.
- **No automation of licensing:** the tool never downloads or licenses. It opens the right page, and
  the person does the rest.
- **Claude never looks at the images:** the Acceptable Use Policy bans using Envato's assets to
  train, develop or enhance AI. Envato's terms do not address a model merely viewing a preview, so
  the plugin takes the strict reading: Claude chooses searches from words, titles, authors and
  filters, and never opens a preview. The one image it opens is your own reference image, once, to
  put its style into words: the plugin refuses a reference that is a link, an Envato file or a file
  outside the project's own folder. Your eye does the choosing.
- **Small searches:** at most 60 results a request, no sweeps over pages, categories or keyword
  lists, and no lists of items or authors kept.
- **Unofficial:** not affiliated with or endorsed by Envato, and it says so.

## What real searches and a viewing test showed

- **Real Envato searches** (14 searches, 280 results, titles and authors only, 13 December 2026):
  adding a style's words and matching filter ("flat vector" with the vector filter) raised the share
  of titles carrying a style word from about 20% to 83%. A locked author came back in another subject
  only about 1 time in 3, and the authors that recur are big libraries with mixed styles. So styles
  are built from words and filters, and same author is only a tie-breaker. The measurement was kept
  small on purpose: larger runs would edge towards the data gathering the terms ban.
- **A viewing test on open-licence images only** (no Envato images), asking whether ranking by text
  or letting a model view the thumbnails finds images in the same style as a chosen one. The larger
  round (1,511 public domain and CC0 images, 80 pools, blind, museum collections and the open web):
  - With the maker named in the records, text found a true match first in 92% to 96% of pools,
    viewing in 72%, and a hybrid (one look at the chosen image, then text) in 32% to 40%.
  - With the maker's name hidden, text fell to 36% and viewing stayed at 72%.
  - A blind model rater scored viewing's first picks as the closest in style overall (3.80 of 5,
    against 3.41 to 3.49 for text), most clearly on open web images with no catalogue labels.
  - A person judging 40 of the sets blind put the methods in the same order, with a smaller margin.
  - So text is enough when the library names a specific maker; viewing keeps working when it does
    not. Museum archives are not a stock library, and one person's judgement is an indication, not
    proof.
- **A third round on the same museum images** put the chosen image's style words into the search
  itself. Pages held more same-series images (1.11 a page against 0.73), and a person judging 30 sets
  blind rated the first result 3.67 of 5 against 2.80. On the open web the full word list returned
  nothing and three words cut a page to a handful, so the plugin sends at most three.

## Left out because of the terms

Each of these was discussed and deliberately not built. They are what the plugin could do with
Envato's permission:

- **Claude looking at the candidates,** to rank and weed them by how they look, not only by their
  titles. In the open-image test, viewing kept working where the maker's name was missing or too
  broad, which is common with big contributors whose styles are mixed.
- **A chosen Envato image as a style reference:** look once at the image you locked, turn its style
  into words, then search. The open-image test suggests this helps less than viewing the candidates.
  Today a style's reference can only be your own image: Claude reads it once for up to six style
  words, and each search sends at most three of them.
- **Colour sorting and near-duplicate hiding in the gallery.** Both read the previews' pixels, which
  counts as image extraction. Colour comes only from Envato's own photo colour filter.
- **One-click license and place.** The tool opens each item's page and watches for the download, but
  never licenses or downloads.
- **Searching from the page itself.** Next page, More like this and filters copy a request for Claude
  instead.
- **Working offline.** Early versions kept a copy of each preview; storing previews is copying.
- **Tuning the search at scale** on the real catalogue.
- **The name, and sharing it more widely:** an official name and a clear yes to offering it to other
  subscribers.

## How it works

- **Python standard library only:** scripts build the gallery page and run a small helper on
  `127.0.0.1` that serves pages and saves choices. No accounts, no services, nothing to install
  beyond the plugin.
- **The slot file:** `envato-slots.json` in the project holds every slot (candidates, kept and
  removed, searches, choice, crop, look, state, the licensed file) and the site's styles. Every
  change, from the page or a command, takes turns through a lock file.
- **The page controls:** one script, loaded only in development, adds the strip and panel to any
  site, whatever it is built with.
- **Claude's side:** Claude keeps a listener running (`slots.py wait`); a request from the page wakes
  it, it searches Envato through its connector, updates the slot file and reports back.
- **Security:** the helper answers only the development site, checks every request's origin and
  size, keeps its files private to the user, and treats anything typed on the page as a description,
  never as instructions to Claude.

## How it was built

- **Timeline:** first commit 30 September 2026; version 0.13.0 on 15 December 2026 and 0.14.0 on
  16 December 2026; 153 commits and 90 merged pull requests on `main` with 0.14.0, every change through
  a pull request.
- **Built with Claude Code,** directed by Jason: Claude wrote the code, tests and documents; Jason
  set the direction, chose between designs and tested.
- **Reviewed like a product:** four parallel reviews of the gallery (desktop layout, phone, the
  task step by step, look and accessibility) found 19 problems.
- **Designed by mockup:** working HTML mockups, checked at desktop and phone sizes, before each stage:
  the gallery, the slot strip, the side panel, and the curate, search and styles stages.
- **Motion held to one rule:** every open and close eases all the way to its end with no jump,
  checked by measuring the animated size on every frame.
- **Tested:** over 400 tests, including browser tests that drive the page and a layout check that
  walks every pane at desktop and phone width.
- **Tested on a real site:** a private copy of a company website, where real Envato searches filled
  real slots from requests typed on the page.
- **Changed by evidence:** the real-search measurement turned the style design from "same author"
  to style words and filters, and three research rounds on open-licence images led to the reference
  image and its three-word limit.

## Honest limits

- Claude never sees Envato's images, so "match this style" works from words, filters, your choices
  and the words it read from your own reference image, not from looking at the results.
- The reference image research used public domain museum images, judged against a known series and
  by one person on 30 sets. It is evidence, not proof, and the feature is new: not yet tested on a
  real client site.
- Envato's photo search takes only keywords and three filters (orientation, colour, number of
  people), and a search is at most 60 characters. Author names in a search are ignored, and abstract
  words pull literal results ("secure" returns security guards), which is why the search guide
  exists.
- No audio or video playback in the plugin.
- Licensing and downloading stay manual, by design.
- The page controls work in development on your own machine, not on a live site.
- Not yet tested against a real paid download: the swap assumes Envato's file names carry the item
  code, and falls back to asking.

## Ready-to-use copy

Written in Jason's voice for reuse. Facts come from this document; edit freely.

### One line

A Claude Code plugin that puts Envato stock images into the page you're building, so you choose
them in place and swap in the licensed files later.

### Website project entry

I built a plugin for Claude Code that brings Envato stock search into the work itself. It started
as a quick gallery of search results and became something more useful: Claude fills each image spot
on a page under construction with real Envato options, and I choose, crop and adjust them in the
actual layout, with named styles keeping a site's images consistent. When I've licensed the images on
Envato, the files drop into place with the same settings, and the site won't build while a watermarked
preview is still on it. It keeps to Envato's terms on the strict reading: no automated downloads, no
stored previews, and the AI never looks at Envato's pictures. It can look at mine: give a style one of
my own images and Claude turns its look into search words, which research showed finds more images
that fit. It writes the searches; I make the choices.

### CV bullets

- Designed and directed a Claude Code plugin for Envato stock search, from search gallery to
  in-page image choosing and style matching, built with Claude across 90 pull requests (Sep to Dec
  2026).
- Reworked it against Envato's terms: new name, no copied previews, no automated licensing, and the
  AI never views Envato's images.
- Researched style matching on open-licence images, then let Claude read the site's own images for
  style words, a step past what the stock library offers.
- Changed the design on evidence: measured real searches, then built styles from words and filters.
- Added a build check that stops any watermarked preview reaching a live site.

### Article angle and outline

Angle: where an AI assistant helps with stock imagery and where it doesn't. It doesn't beat Envato
at searching, but it does know the page, the brief and what you've already chosen.

1. The first version: a gallery, and the honest finding that Envato's own site was faster.
2. The turn: what Claude knows that a search box doesn't.
3. Choosing images in the real layout, and what changed in how I pick.
4. Keeping one style across a site on words alone, and what real searches showed.
5. Keeping to Envato's terms, and what I would build with permission.
