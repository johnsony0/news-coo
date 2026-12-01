# morgans

A morning news briefing: yesterday's news grouped by section, with friendly, Morning Brew-style write-ups by Claude. Rebuilt nightly by GitHub Actions and served from GitHub Pages at `https://johnsony0.github.io/morgans/`.

## How it works

| Step | Script | Runs |
| --- | --- | --- |
| Fetch RSS + Guardian + NYT into `data/raw/` | `src/fetch.py` | every 4 h (`fetch.yml`) and once more at build time |
| Filter to day D, embed (fastembed, local), cluster, rank, attach Guardian full text | `src/cluster.py` | nightly (`build.yml`) |
| Summarize each event and each section with `claude -p` (all tools disabled) | `src/summarize.py` | nightly |
| Find an openly licensed Wikimedia Commons photo per story (no key) | `src/images.py` | nightly |
| Render HTML from `data/editions/*.json`: home page = top stories + morning quiz, one page per section | `src/render.py` | nightly |

- **Committed:** only `data/editions/YYYY-MM-DD.json`, the archive.
- **Not committed:** `data/raw/` (scratch items, kept between runs in the Actions cache and pruned after 3 days), `data/work/` and `site/` (rebuilt every night).
- **Failure fallback:** if Claude is unavailable or rate-limited, the edition is still published with outlet headlines and blurbs.

## Notes

- The top stories page ends with a short multiple-choice quiz on the day's stories, written in the same Claude call as the morning note (no extra usage). Answers and the daily streak are saved in the browser. Blurb-only editions have no quiz.

- Repo is `morgans`, not `morning-news`.
- Embeddings use `fastembed` (ONNX) instead of `sentence-transformers`: same MiniLM model, no PyTorch install.
- Raw items are kept in the Actions cache, not committed.
- Reuters, AP and WSJ have no working RSS feeds (checked Dec 1, 2026). They're replaced by BBC News and Christian Science Monitor (center), CNBC (business/economy), and New York Post and Washington Times (lean right). Ratings marked `# verify` in `config/sources.yaml` need checking on AllSides.

## Run locally

```sh
py -3.12 -m venv .venv
.venv/Scripts/pip install -r requirements.txt      # macOS/Linux: .venv/bin/pip
cp .env.example .env                               # add your Guardian / NYT keys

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
SUMMARIZE_LIMIT=3 .venv/Scripts/python src/summarize.py    # 3 stories + 1 call for the morning note and quiz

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

- `morgans:quiz:YYYY-MM-DD`: your answers for that edition, so a reload keeps your progress.
- `morgans:quiz-days`: the edition dates whose quiz you finished (last 400 kept).

The streak is the number of consecutive edition dates you finished, counting back from the edition you're on. It's per browser and per device (phone and laptop keep separate streaks). Clearing site data or using private browsing resets it. A missed nightly build leaves a gap that breaks it, though you can fill the gap by finishing that day's quiz from the archive.

Useful environment variables for `summarize.py`:

- `NO_AI=1`: skip Claude and write a blurb-only edition.
- `SUMMARIZE_LIMIT=N`: summarize only the first N events, to save usage while testing.
- `CLAUDE_BIN`: path to `claude` if it isn't on PATH.
- `CLAUDE_MODEL`: model alias, `haiku` by default.
- `CLAUDE_EFFORT`: `low` by default; higher levels spend more thinking tokens.

## Photos

Story photos come from Wikimedia Commons, matched to the story's main person, organisation or place (the AI suggests a Wikipedia article and Python also extracts names from the text). Only freely licensed photos are used (CC BY, CC BY-SA, CC0, public domain); SVG flags/logos, small images and "fair use" files are skipped, and a story with no good match shows no photo. Each photo is captioned as a file photo of the subject, with the author, license and a link to its Commons page, as the licenses require. Images load from Wikimedia's servers; nothing is copied into the repo.

No API key, but Wikimedia's [User-Agent policy](https://w.wiki/4wJS) requires scripts to include a contact (a URL or email), or the API answers 403. Set `WIKI_CONTACT` in `.env` for local runs and as a repository **variable** (Settings → Secrets and variables → Actions → Variables) for the workflow. Without it, the photo step is skipped.

```sh
.venv/Scripts/python src/images.py                          # yesterday's edition
.venv/Scripts/python src/images.py --file data/editions/2026-11-30.json   # add photos to an older edition
```

## GitHub setup

1. **Settings → Pages → Source:** GitHub Actions.
2. **Settings → Secrets and variables → Actions:** add `GUARDIAN_API_KEY`, `NYT_API_KEY` and `CLAUDE_CODE_OAUTH_TOKEN` as secrets, and `WIKI_CONTACT` as a variable. Never add `ANTHROPIC_API_KEY`.
3. **Actions tab:** run `fetch`, then `build`, manually once (`workflow_dispatch`). `build` takes an optional date.

`CLAUDE_CODE_OAUTH_TOKEN` comes from running `claude setup-token` on your own machine. It is valid for one year, so set a renewal reminder for 11 months after you create it.
