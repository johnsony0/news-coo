# Morning News Compilation — Build Plan

Dec 1, 2026 · @jy

## Overview

A static site, rebuilt every night by GitHub Actions and hosted free on GitHub Pages, shows the previous day's news grouped by section with short Claude-written summaries. Hosting costs $0; AI runs on the Claude subscription, so there is no separate bill.

- **Reader:** one person (me), reading each morning.
- **Edition:** the news of day D (midnight to midnight, America/New\_York), published shortly after 12:15 AM on D+1.
- **Sections:** Top stories, Politics, Business, Economy, World, Tech (editable list in `config/sections.yaml`).
- **Constraints:** no paid hosting, no paid news API, minimal AI tokens, no secrets in the repo.
- **Development:** continued in VS Code with Claude Code, using this doc as the spec.

## Architecture

Everything runs in one public GitHub repo: GitHub Actions does the work, the repo stores the data, and GitHub Pages serves the result. No server, database or paid service.

&#91;embedded content: nightly pipeline · 2 workflows, 5 build steps\]

Only the Summarize step uses Claude, and only it sees the OAuth token. The build also commits the finished edition JSON back to `data/editions/`.

**Repo layout**

```
morning-news/
  .github/workflows/
    fetch.yml        # every 4 h: fetch.py
    build.yml        # nightly: cluster → summarize → render → deploy
  config/
    sources.yaml     # feeds, APIs, sections, bias ratings
    sections.yaml    # section order and labels
  src/
    fetch.py
    cluster.py       # filter, embed, group, rank
    summarize.py     # claude -p wrapper, prompts, fallback
    render.py
  templates/         # Jinja2: base, day, archive
  data/
    raw/YYYY-MM-DD.jsonl
    editions/YYYY-MM-DD.json
  docs/PLAN.md       # this doc
  requirements.txt
```

## News sources

RSS feeds are the backbone because they are free, keyless and real-time; the Guardian and NYT APIs add fuller text. Free aggregator APIs are skipped: their 12–24 hour delay means a 12:15 AM run cannot see the afternoon's news.

| Source | Access | Free limit | AllSides bias | Notes |
| --- | --- | --- | --- | --- |
| The Guardian | Open Platform API (key) | \~500 calls/day, 1/sec (older docs: 5,000/day) | Left | Full article body via `show-fields=bodyText`; non-commercial |
| New York Times | Developer API (key) | 500 requests/day, 5/min, shared across NYT APIs | Lean Left (news) | Times Newswire per section; abstracts + lead paragraphs only |
| Reuters | RSS | none | Center | Check feed availability; Reuters has dropped feeds before |
| Wall Street Journal | RSS | none | Center (news) | Headlines + blurbs; articles paywalled |
| The Hill | RSS | none | Center | Strong on politics |
| NPR | RSS | none | Lean Left | Section feeds (politics, business, world) |
| AP | RSS / site feed | none | Lean Left (some updates list Left) | Verify a stable feed URL |
| Fox News | RSS | none | Right | Section feeds |
| Washington Examiner | RSS | none | Lean Right | Politics-heavy |

AllSides ratings change over time; keep them in `config/sources.yaml` (name, feed URLs, bias, section mapping) and review a few times a year.

**Skipped:** NewsData.io (200 credits/day, 12 h delay, no full text), GNews (100 requests/day, 12 h delay), NewsAPI.org (100 requests/day, 24 h delay, dev-only), Currents (free tier terms vary).

## Pipeline

Two workflows: a light fetch every 4 hours that only saves raw items, and a nightly build that turns the day's items into an edition. Everything except step 6 is plain Python with no AI.

1. **Fetch (every 4 h, `fetch.yml`):** read every feed and API in `config/sources.yaml`; append new items to `data/raw/YYYY-MM-DD.jsonl` (title, link, source, section, published time, blurb, full text if available). De-duplicate by URL. This stops busy RSS feeds from rolling stories off before midnight.
2. **Filter (nightly, `build.yml`, \~12:15 AM ET):** keep items published between 00:00 and 23:59 America/New\_York on day D.
3. **Group:** embed `title + blurb` with `sentence-transformers/all-MiniLM-L6-v2` (local, CPU, free); agglomerative clustering on cosine distance. Two thresholds: tight (\~0.25) = same story, loose (\~0.45) = same event, different angle (e.g. "South China Sea oil spill" and its stock-market impact).
4. **Rank each event:** score = distinct outlets covering it (main signal) + bonus if in an outlet's top-stories feed + bonus if both left- and right-rated outlets covered it. Keep the top \~5–8 events per section.
5. **Enrich top events:** attach Guardian body text and NYT abstracts/lead paragraphs where the event has them, capped at \~1,500 words per event.
6. **Summarize (Claude):** pass 1 per event, pass 2 per section (see AI summaries).
7. **Save:** write `data/editions/YYYY-MM-DD.json` (events, summaries, links, sources, bias tags).
8. **Render:** Jinja2 templates turn the edition JSON into `site/index.html`, `site/YYYY-MM-DD.html` and an archive page.
9. **Publish:** commit `data/` back to the repo, then deploy `site/` with `actions/upload-pages-artifact` + `actions/deploy-pages`.

**Stack:** Python 3.12, `feedparser`, `httpx`, `sentence-transformers`, `scikit-learn`, `jinja2`, `pyyaml`, `python-dateutil`.

## AI summaries

The nightly build installs the Claude Code CLI and calls it in non-interactive mode, signed in with a subscription OAuth token, so usage counts against the Claude plan's normal limits instead of a separate API bill. Roughly 30–60K tokens a night with a Haiku-class model.

**How it runs**

- **Token:** generated once on your own machine with `claude setup-token` (browser sign-in, valid 1 year). Stored as the GitHub secret `CLAUDE_CODE_OAUTH_TOKEN`.
- **Install in the workflow:** `npm install -g @anthropic-ai/claude-code`.
- **Call from Python:** `subprocess.run(["claude", "-p", "--model", "haiku", "--output-format", "json"], input=prompt, ...)`, then parse the JSON result. Wrap it in `summarize.py` so the backend can later switch to the API SDK without touching the rest.
- **No tools:** run with all tools disallowed (no Bash, file edits or web access). The model only reads the prompt and writes text, so instructions hidden in a news article can't make it do anything.
- **Only one auth method:** never set `ANTHROPIC_API_KEY` in the same job; Claude Code would use it instead of the subscription.
- **Failure fallback:** if a call fails or hits a limit, publish the edition with outlet blurbs and no AI summary rather than failing the build.

**Pass 1 — one call per event (top \~5–8 events per section)**

Input: every outlet's headline and blurb for the event, plus any full text from step 5, each labelled with its outlet and bias rating. Output JSON:

- `headline`: neutral one-line title
- `what_happened`: 2–3 sentences
- `key_numbers`: list, may be empty
- `why_it_matters`: 1–2 sentences
- `what_next`: 1 sentence, or null
- `framing`: when left- and right-rated outlets both covered it, one sentence on how their emphasis differs; else null
- `sources`: outlets each claim came from

Prompt rules: use only facts in the supplied text; attribute claims to outlets; no opinions; say "unclear" rather than guess.

**Pass 2 — one call per section**

Input: the pass 1 summaries for that section. Output: a 3–5 bullet "today in {section}" overview shown at the top of the section.

**Upgrade path:** for more depth, use a Sonnet-class model for pass 2 or for the day's top 3 events only.

## Secrets and security

The OAuth token signs in as your whole Claude subscription (inference only), so it gets the strictest handling in the repo. Three secrets, all in Settings → Secrets and variables → Actions:

| Secret | Used by | Renewal |
| --- | --- | --- |
| `CLAUDE_CODE_OAUTH_TOKEN` | `build.yml`, summarize step only | Yearly: rerun `claude setup-token`, replace the secret |
| `GUARDIAN_API_KEY` | `fetch.yml` | None |
| `NYT_API_KEY` | `fetch.yml` | None |

- **Scope secrets to the step:** pass the token via `env:` on the summarize step alone, not the whole job.
- **Triggers:** `schedule` and `workflow_dispatch` only. No `pull_request` or `pull_request_target`, so outside code never runs with secrets.
- **Never print secrets:** no `echo`, no debug dumps of `os.environ`; GitHub masks known secrets in logs, but don't rely on it. Logs are public on a public repo.
- **Minimal permissions:** `permissions: contents: write, pages: write, id-token: write` on the build job; `contents: write` on fetch.
- **Pin actions:** use official `actions/*` at a fixed major version; no third-party actions in the job that holds the token.
- **Local dev:** keys in `.env` (listed in `.gitignore`), loaded with `python-dotenv`.
- **If the token leaks:** generate a new token, replace the secret, and revoke the old one in your Claude account settings (if it isn't listed there, contact Claude support).
- **Renewal reminder:** the token lasts one year; add a dated reminder for 11 months after creation.

## Storage and limits

Nothing here comes near a limit: a year of editions is about 10–40 MB of JSON against GitHub's recommended 1 GB per repo.

| Limit | Value | Our use |
| --- | --- | --- |
| Repo size | Ideally < 1 GB, strongly recommended < 5 GB; files > 100 MiB blocked | \~50–150 KB/day of JSON |
| Published Pages site | 1 GB max; 100 GB/month soft bandwidth | A few MB; one reader |
| Pages deploy | Times out after 10 minutes | Seconds |
| Actions minutes | Unlimited on public repos | \~7 runs/day |
| Claude usage | Subscription limits (5-hour session + weekly) | \~2 short calls per event, once a night |

**Rules that keep it small:** commit only `data/` (JSON); build HTML at deploy time and never commit it; never commit images (link to the outlet's).

**Schedule caveats**

- GitHub cron is UTC: 12:15 AM ET = `15 5 * * *` in winter (EST) and `15 4 * * *` in summer (EDT). Run at `15 5 * * *` year-round (12:15 AM EST / 1:15 AM EDT) and let the script compute "yesterday" in America/New\_York.
- Scheduled runs can start late, sometimes by hours on new repos. If that becomes a problem, trigger `workflow_dispatch` from a free external cron service.
- Scheduled workflows pause after 60 days without repo activity; the nightly data commit keeps the repo active.
- Free GitHub Pages needs a **public** repo, so the site and code are public. Secrets stay private.

## Build checklist

Work in this order; each milestone produces something you can run locally before it touches GitHub. In VS Code, point Claude Code at this doc (export it as Markdown into `docs/PLAN.md`) and take one milestone at a time.

**Setup**

- [ ] Create a public GitHub repo `morning-news`; clone it and open it in VS Code
- [ ] Add `docs/PLAN.md` (this doc), `.gitignore` (`.env`, `__pycache__/`, `site/`), `requirements.txt`
- [ ] Register free keys: Guardian Open Platform, NYT Developer; put them in `.env`
- [ ] Run `claude setup-token` locally; save the token as the `CLAUDE_CODE_OAUTH_TOKEN` repo secret
- [ ] Add `GUARDIAN_API_KEY` and `NYT_API_KEY` repo secrets
- [ ] Settings → Pages → Source: GitHub Actions

**Milestone 1 — fetch**

- [ ] `config/sources.yaml`: each source's feed URLs, sections, AllSides rating; verify every URL returns items
- [ ] `fetch.py`: RSS + Guardian + NYT into `data/raw/YYYY-MM-DD.jsonl`, de-duplicated by URL

**Milestone 2 — group and rank**

- [ ] `cluster.py`: filter to day D (America/New\_York), embed, cluster, rank
- [ ] Tune the two thresholds on 2–3 real days of data

**Milestone 3 — summarize**

- [ ] `summarize.py`: pass 1 and pass 2 via `claude -p`, JSON out, fallback to blurbs
- [ ] Read a week of summaries for accuracy before trusting them

**Milestone 4 — site**

- [ ] `render.py` + `templates/`: today page, per-day archive pages, archive index; readable on a phone

**Milestone 5 — automate**

- [ ] `.github/workflows/fetch.yml`: every 4 hours (`0 */4 * * *`)
- [ ] `.github/workflows/build.yml`: `15 5 * * *` + `workflow_dispatch`; commit `data/`, deploy `site/`
- [ ] Trigger both manually once; check the live site

**Later**

- [ ] Reminder to renew the OAuth token in 11 months
- [ ] Optional: a "framing" badge filter, search across the archive, email digest

## Sources

- [Claude Code: GitHub Actions](https://code.claude.com/docs/en/github-actions) — `CLAUDE_CODE_OAUTH_TOKEN`, `claude setup-token`
- [Claude Code: authentication for teams and CI](https://code.claude.com/docs/en/team) — one-year token, inference only
- [GitHub: About large files](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github) — repo size guidance
- [GitHub Pages limits](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits)
- [GitHub Actions billing](https://docs.github.com/en/actions/reference/usage-limits-billing-and-administration) — free on public repos, 60-day pause
- [AllSides Media Bias ratings](https://www.allsides.com/media-bias)
- [NewsAPI pricing](https://newsapi.org/pricing) · [GNews](https://gnews.io) · [NewsData.io docs](https://newsdata.io/docs)
