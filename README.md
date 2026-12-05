# News Coo

A morning news briefing: yesterday's news grouped by section, with friendly, conversational write-ups by Claude. Rebuilt nightly by GitHub Actions and served from GitHub Pages at `https://johnsony0.github.io/news-coo/`.

## How it works

| Step | Script | Runs |
| --- | --- | --- |
| Fetch RSS feeds into `data/raw/` | `src/fetch.py` | every 4 h (`fetch.yml`) and once more at build time |
| Filter to day D, embed (fastembed, local), cluster, rank | `src/cluster.py` | nightly (`build.yml`) |
| Summarize each event and each section with `claude -p` (all tools disabled) | `src/summarize.py` | nightly |
| Find an openly licensed Wikimedia Commons photo per story (no key) | `src/images.py` | nightly |
| Add the day's market closes for `config/markets.yaml` (no key) | `src/markets.py` | nightly |
| Add today's and tomorrow's weather (Open-Meteo, no key) | `src/weather.py` | nightly |
| Render HTML from `data/editions/*.json`: home page = top stories + morning quiz, one page per section | `src/render.py` | nightly |

- **Committed:** only `data/editions/YYYY-MM-DD.json`, the archive.
- **Not committed:** `data/raw/` (scratch items, kept between runs in the Actions cache and pruned after 3 days), `data/work/` and `site/` (rebuilt every night).
- **Failure fallback:** if Claude is unavailable or rate-limited, the edition is still published with outlet headlines and blurbs.

## Run locally

```sh
py -3.12 -m venv .venv
.venv/Scripts/pip install -r requirements.txt      # macOS/Linux: .venv/bin/pip
echo WIKI_CONTACT=<your URL or email> > .env       # optional: needed for photos (see Photos)

.venv/Scripts/python src/fetch.py
.venv/Scripts/python src/cluster.py                # EDITION_DATE=YYYY-MM-DD to pick a day
.venv/Scripts/python src/summarize.py              # uses your normal `claude` login
.venv/Scripts/python src/render.py                 # open site/index.html
```

### Dev server

View the site locally while you edit it, with no commit or GitHub build needed. It re-renders and reloads the browser whenever `templates/`, `src/render.py` or `data/editions/` change. It writes to `data/work/dev-site/`, so `site/` is untouched, and needs nothing beyond `requirements.txt`.

It renders the editions in `data/editions/`, so pull first to get the ones the nightly build committed:

```sh
git pull
```

Then run one of these from the repo root (PowerShell or Git Bash):

```sh
# Real editions, exactly as they'll look on the live site
.venv/Scripts/python src/dev.py

# Same editions filled with placeholder AI text and a quiz: use this to work on
# the layout without spending Claude credits
.venv/Scripts/python src/dev.py --sample

# Open it on your phone too (same Wi-Fi): browse to http://<your-PC's-IP>:8000
.venv/Scripts/python src/dev.py --sample --host 0.0.0.0

# Use another port if 8000 is taken
.venv/Scripts/python src/dev.py --port 8080
```

Open http://localhost:8000 and leave the page open: save a template and the browser refreshes by itself. Stop the server with `Ctrl+C`. On macOS/Linux use `.venv/bin/python` instead of `.venv/Scripts/python`. To find your PC's IP on Windows, run `ipconfig` and use the "IPv4 Address"; Windows Firewall may ask once whether to allow Python on private networks.

To test the full pipeline locally without AI, build a blurb-only edition and the dev server picks it up:

```sh
.venv/Scripts/python src/fetch.py
.venv/Scripts/python src/cluster.py
NO_AI=1 .venv/Scripts/python src/summarize.py          # PowerShell: $env:NO_AI=1; .venv/Scripts/python src/summarize.py
```

This overwrites `data/editions/<yesterday>.json`, which may be a real AI edition you pulled. Afterwards, restore it with `git checkout -- data/editions` (or delete a new file you don't want), and don't commit a test edition.

### Test the AI summaries locally

This uses your own Claude login, so it counts against your plan's usage. `SUMMARIZE_LIMIT` caps how many stories are sent to Claude. The `claude` CLI must be on PATH, or point `CLAUDE_BIN` at it (the VS Code extension ships one at `~/.vscode/extensions/anthropic.claude-code-<version>/resources/native-binary/claude.exe`).

Git Bash:

```sh
export EDITION_DATE=2026-11-30                 # a day you have raw items for (data/raw/)
.venv/Scripts/python src/cluster.py
SUMMARIZE_LIMIT=3 .venv/Scripts/python src/summarize.py    # 3 stories + 1 call for the quiz

mkdir -p data/work/ai-test && mv data/editions/$EDITION_DATE.json data/work/ai-test/
git checkout -- data/editions                  # put back the committed edition
.venv/Scripts/python src/dev.py --editions data/work/ai-test
```

PowerShell:

```powershell
$env:EDITION_DATE = "2026-11-30"
.venv/Scripts/python src/cluster.py
$env:SUMMARIZE_LIMIT = "3"; .venv/Scripts/python src/summarize.py
New-Item -ItemType Directory -Force data/work/ai-test; Move-Item -Force "data/editions/$env:EDITION_DATE.json" data/work/ai-test/
git checkout -- data/editions
.venv/Scripts/python src/dev.py --editions data/work/ai-test
```

`summarize.py` prints the token usage at the end and saves it in the edition's `usage` field:

```
Edition 2026-11-30: 33 events, 3 summarized by Claude (4 calls).
Tokens: 8 in + 13,493 out (of which ... thinking), 22,181 cache write, 0 cache read = 35,682 total; API-price estimate $0.0126
```

**What a night costs (measured Dec 1, 2026, Haiku, effort `low`):** about 8,000–9,000 tokens per call. Roughly 4,600 of those are Claude Code's own fixed context (cached after the first call), and 2,000–3,000 are output, most of it the model thinking before it writes, which can't be turned off from the CLI. A full night is about 37 calls (around 31 stories plus 6 section calls), so roughly **300K tokens, about 100K of them output**. That's about $0.07–0.10 at API list prices, or $2–3 a month. On the subscription it counts against your plan's usage limits rather than being billed. The edition's `usage` field records the real numbers every night.

### Quiz streak

Quiz answers and the streak live in the browser's `localStorage` (not cookies), so nothing is sent anywhere:

- `newscoo:quiz:YYYY-MM-DD`: your answers for that edition, so a reload keeps your progress.
- `newscoo:quiz-days`: the edition dates whose quiz you finished (last 400 kept).
- The New York tab's quiz uses the same keys with `:local` added (`newscoo:quiz:YYYY-MM-DD:local`, `newscoo:quiz-days:local`), so it has its own streak.

The streak is the number of consecutive edition dates you finished, counting back from the edition you're on. It's per browser and per device (phone and laptop keep separate streaks). Clearing site data or using private browsing resets it. A missed nightly build leaves a gap that breaks it, though you can fill the gap by finishing that day's quiz from the archive.

Useful environment variables for `summarize.py`:

- `NO_AI=1`: skip Claude and write a blurb-only edition.
- `SUMMARIZE_LIMIT=N`: summarize only the first N events, to save usage while testing.
- `CLAUDE_BIN`: path to `claude` if it isn't on PATH.
- `CLAUDE_MODEL`: model alias, `haiku` by default.
- `CLAUDE_EFFORT`: `low` by default; higher levels spend more thinking tokens.

## New York tab

The top 4 New York City stories, with their own quiz. It goes through the same pipeline as the other sections: its feeds are tagged `section: local` in `config/sources.yaml` (NYT N.Y./Region, NY Post Metro, Gothamist, THE CITY, amNY, City & State NY), and `config/sections.yaml` gives it `quiz: true`, `in_top: false` (its stories never go into Top stories, so the tab always has its own 4) and `guess: false` (stories from national feeds aren't moved into it by similarity). NYC stories are often covered by only one or two local outlets, so the coverage bar says less here, and the local outlets' bias ratings are unverified. It adds about 6 Claude calls a night (4 stories, the "At a glance" bullets and the quiz).

## Reading features

- **Story write-ups:** two short paragraphs summarizing the event itself, drawn from all the articles together, not a tour of what each outlet said. Outlets are named only where they disagree on a fact.
- **Offline reading:** a small service worker (`templates/sw.js`, copied to `site/sw.js`) saves every section page of the edition you open, so you can switch sections without a connection. Pages are always fetched fresh when online; the saved copy is only a fallback. It lives in the browser's Cache Storage for the site: the undated pages are overwritten by each new edition, dated pages are dropped after 7 days, and clearing the site's data in the browser removes it all. Photos aren't saved.
- **Lab A/B:** design experiments get a "Lab A/B" button in the bottom-right corner, shown only on the dev server (`src/dev.py`) or with `render.py --lab`, never on the live site. List an experiment in `LAB` in `src/render.py` and put its B styles (scoped to `.lab-<id>-b`) in `templates/_lab.html`; once it wins, make it the default and remove it.
- **Weather sky:** today's forecast as a slow background animation behind the tiles: sun glow, drifting clouds (also fog and overcast), rain, snow, or rain with a dim flash for storms. CSS only (`render.sky_kind()` picks the kind; styles in `templates/base.html`), and still for readers with reduced motion.
- **Coverage bar:** under each headline, how many left / center / right outlets covered the story (ratings from `config/sources.yaml`).
- **Read tracking:** a story counts as read once you've scrolled to its end. Read stories get a tick in the rundown and "Read ✓" by their label, and section counts in the sidebar and "Keep reading" switch to "N left" (then ✓) once you've started a section. Saved per edition in the browser (`localStorage` key `newscoo:read:<date>`), like the quiz streak.

## Home page extras

The top stories page opens with a short note on today's **weather** and yesterday's **markets** (built from the data below with plain Python: no AI, and no recap of the news, since the page is already the summary), then the weather and markets boxes. It ends with the quiz.

**Weather:** today's and tomorrow's forecast ("today" is the morning you read it) from Open-Meteo: free, no key, one request per build. The location isn't in the code: set `WEATHER_PLACE` (label), `WEATHER_LAT`, `WEATHER_LON` and optionally `WEATHER_UNITS=celsius` in `.env` and as repository **variables**. It defaults to New York in °F.

**Markets:** each symbol's close and daily change on the edition day, in four groups of five:

| Group | Symbols |
| --- | --- |
| US | S&P 500, Nasdaq, Dow, 10-year and 30-year Treasury yields (change in basis points) |
| World | KOSPI, Nikkei 225, Shanghai Composite, Hang Seng, Euro Stoxx 50 |
| Vanguard | VTI, VOO, VXUS, VT, BND |
| Commodities | Gold, Brent crude, WTI crude, natural gas, copper |

Edit them in [config/markets.yaml](config/markets.yaml) (Yahoo Finance tickers; `kind: yield`, `prefix` and `unit` control formatting). Each market's day is its own local trading day; on weekends and holidays the last close is shown with its date. Data comes from Yahoo Finance's public chart endpoint: free and keyless, about 20 small requests and a few seconds per build. It's unofficial and undocumented, so it could change or be blocked; if it fails, the box is left out.

```sh
.venv/Scripts/python src/markets.py --file data/editions/2026-11-30.json   # add closes to an edition
.venv/Scripts/python src/weather.py --file data/editions/2026-11-30.json   # add the forecast
```

## AI usage per night

About 48 Claude calls: one per story (6 top + 4 each for New York, Politics, Business, Economy, World, Tech, Science and Health), one per section for its "at a glance" bullets (not top stories), and one for each quiz (top stories and New York). At about 3K tokens per call (measured on the Nov 30, 2026 edition) that's roughly **110–130K tokens a night** (about $0.04–0.05 at API list prices). On the subscription it counts against your plan's usage limits rather than being billed. Weather, markets and photos use no AI. Each edition's `usage` field records the real numbers.

## Photos

Story photos come from Wikimedia Commons, matched to the story's main person, organisation or place (the AI suggests a Wikipedia article and Python also extracts names from the text). Only freely licensed photos are used (CC BY, CC BY-SA, CC0, public domain); SVG flags/logos, small images and "fair use" files are skipped, and a story with no good match shows no photo. Each photo shows as a small square beside the story's headline, with a credit line underneath (subject as a file photo, author, license, link to its Commons page), as the licenses require. Images load from Wikimedia's servers; nothing is copied into the repo.

No API key, but Wikimedia's User-Agent policy requires scripts to include a contact (a URL or email), or the API answers 403. Set `WIKI_CONTACT` in `.env` for local runs and as a repository **variable** (Settings → Secrets and variables → Actions → Variables) for the workflow. Without it, the photo step is skipped.

```sh
.venv/Scripts/python src/images.py                          # yesterday's edition
.venv/Scripts/python src/images.py --file data/editions/2026-11-30.json   # add photos to an older edition
```

## Troubleshooting a build

Problems in the summary, photo, markets and weather steps never fail the build. Instead they show as **yellow warnings** at the top of the run's summary page (Actions tab > the run), each with the likely cause and fix. For example:

- **Photos skipped: WIKI_CONTACT missing.** Add `WIKI_CONTACT` as a repository **Variable**, not a Secret (Settings > Secrets and variables > Actions > Variables). Values saved under Settings > Environments > github-pages don't reach the build job.
- **Summaries: token missing / no AI summaries.** The warning quotes the first Claude error and says whether it looks like auth, an expired token, a usage limit, a CLI flag change or a timeout.
- **Markets: some quotes missing.** Lists each failed ticker and why (HTTP status, bad ticker).
- **Weather: using default location / bad location.** `WEATHER_LAT`/`WEATHER_LON` are missing, not plain numbers, or swapped.

Each step's log also prints whether its settings arrived (e.g. `WIKI_CONTACT: set (36 chars)`) without printing the values. Locally the same warnings print as `WARNING [...]` lines.

## GitHub setup

1. **Settings → Pages → Source:** GitHub Actions.
2. **Settings → Secrets and variables → Actions:** add `CLAUDE_CODE_OAUTH_TOKEN` as a secret, `WIKI_CONTACT` as a variable, and optionally `WEATHER_PLACE`, `WEATHER_LAT`, `WEATHER_LON`, `WEATHER_UNITS` as variables (secrets also work for the weather ones). Use the **repository** tabs, not the github-pages environment. Never add `ANTHROPIC_API_KEY`.
3. **Actions tab:** run `fetch`, then `build`, manually once (`workflow_dispatch`). `build` takes an optional date.

`CLAUDE_CODE_OAUTH_TOKEN` comes from running `claude setup-token` on your own machine. It is valid for one year, so set a renewal reminder for 11 months after you create it.
