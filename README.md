# morgans

A morning news briefing: yesterday's news grouped by section, with short Claude-written summaries. Rebuilt nightly by GitHub Actions and served from GitHub Pages at `https://johnsony0.github.io/morgans/`. The full design is in [docs/PLAN.md](docs/PLAN.md).

## How it works

| Step | Script | Runs |
| --- | --- | --- |
| Fetch RSS + Guardian + NYT into `data/raw/` | `src/fetch.py` | every 4 h (`fetch.yml`) and once more at build time |
| Filter to day D, embed (fastembed, local), cluster, rank, attach Guardian full text | `src/cluster.py` | nightly (`build.yml`) |
| Summarize each event and each section with `claude -p` (all tools disabled) | `src/summarize.py` | nightly |
| Render HTML from `data/editions/*.json` | `src/render.py` | nightly |

- **Committed:** only `data/editions/YYYY-MM-DD.json`, the archive.
- **Not committed:** `data/raw/` (scratch items, kept between runs in the Actions cache and pruned after 3 days), `data/work/` and `site/` (rebuilt every night).
- **Failure fallback:** if Claude is unavailable or rate-limited, the edition is still published with outlet headlines and blurbs.

## Changes from docs/PLAN.md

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

Useful environment variables for `summarize.py`:

- `NO_AI=1`: skip Claude and write a blurb-only edition.
- `SUMMARIZE_LIMIT=N`: summarize only the first N events, to save usage while testing.
- `CLAUDE_BIN`: path to `claude` if it isn't on PATH.
- `CLAUDE_MODEL`: model alias, `haiku` by default.

## GitHub setup

1. **Settings → Pages → Source:** GitHub Actions.
2. **Settings → Secrets and variables → Actions:** add `GUARDIAN_API_KEY`, `NYT_API_KEY` and `CLAUDE_CODE_OAUTH_TOKEN`. Never add `ANTHROPIC_API_KEY`.
3. **Actions tab:** run `fetch`, then `build`, manually once (`workflow_dispatch`). `build` takes an optional date.

`CLAUDE_CODE_OAUTH_TOKEN` comes from running `claude setup-token` on your own machine. It is valid for one year, so set a renewal reminder for 11 months after you create it.
