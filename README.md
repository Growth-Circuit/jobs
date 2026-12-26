# jobs

Growth Circuit jobs pipeline. Builds the public dataset for the future `/jobs` board on [growthcircuit.club](https://growthcircuit.club).

The repo started with Nick's first commits:

```
# jobs
first commit
```

This first working version is modeled on [Growth-Circuit/newsletter-events](https://github.com/Growth-Circuit/newsletter-events): code hard rules first, Jev (TypeSafe System One) scores the judgment calls, then code turns scores into **include / review / skip**.

## Run it

```bash
pip install -r requirements.txt
# TYPESAFE_API_KEY must be in the environment; never write it to a file
./run.sh              # uses today's date
./run.sh 2026-12-22
```

Steps: `fetch_sources.py` -> `classify.py` -> `build_dataset.py` -> `privacy_check.py` -> `summarize.py`

Quick checks that do not need `TYPESAFE_API_KEY`:

```bash
python3 test_privacy_check.py
python3 test_build_dataset.py
python3 privacy_check.py data/jobs.json
```

## Sources

1. **marketingengineer.jobs**: GET https://www.marketingengineer.jobs/api/jobs (the feed behind the board the Marketing Engineer Job Post bot reads). Every listing is a candidate and is marked curated.
2. **ATS boards behind the apply links**: Ashby posting API (`https://api.ashbyhq.com/posting-api/job-board/<org>`), Greenhouse boards API (`https://boards-api.greenhouse.io/v1/boards/<board>/jobs`), Lever postings API, plus the ATS boards of companies named in recruiter emails. A cheap title prefilter (`rubric.hard_rules.prefilter_*`) drops unrelated postings before Jev.
   - The same ATS data checks that each listing is still live. A board listing whose apply link is dead is followed to a repost with the same company and title, or marked closed.
   - Workday: scripted requests from this environment get HTTP 429 with a captcha page, so Workday boards are not expanded and Workday listings stay `listed_unverified`. Rippling returns 403 to scripts.
3. **Recruiter emails in Nick's personal inbox** (read-only, through the Gmail connector): `inbox/recruiter_roles.json` lists company, role and a public apply link when one exists. It holds no recruiter names, addresses or email text. Roles with no public link never reach the public dataset.

## Classification

Hard rules (code): Product Marketing Engineer (and Senior/Principal variants) -> skip; product marketing manager/lead titles -> skip; closed at the source -> skip; talent pools / general applications -> skip; RevOps / Revenue Operations titles -> skip (Nick, Dec 22 2026); Stuut `"Marketing Engineer"` -> include (Nick approved, Dec 22 2026); titles matching `Marketing Operations` or `GTM Strategy & Operations` -> review (Nick has not decided to drop them; they stay off the public board and visible for a yes/no).

Jev (`rubric.json`, model `jev-1.16.0`): scores `me_fit` and `builder_signal` (5 levels each); Nouls for `product_marketing_engineer`, `sales_or_recruiting`, `pure_engineering`, `closed_or_not_job`, `channel_execution`; Choice for category.

Policy (code): composite = 0.7 `me_fit` + 0.3 `builder_signal`. Include at composite >= 0.62 with `me_fit` >= 0.6. Skip below 0.42 or `me_fit` < 0.3. Otherwise review. A skip-flag Noul >= 0.7 skips. An include whose `channel_execution` Noul is >= 0.6 goes to review.

Jobs already on the board: a job that is still open stays when Jev puts it in review, because scores near a cutoff move between runs. Clear skips and closed jobs still come off. The ATS boards of listed jobs are checked every run, with or without an inbox file.

Overrides: no public apply link -> never public (review at most, flagged). Curated board listings that Jev would skip -> review. Unverified non-curated listings that would be included -> review.

## Outputs

- `data/jobs.json`: public dataset (schema below). This is the only pipeline output that belongs in git.
- `private/review.json`: review and skip items with scores, reasons, verification and inbox refs
- `private/state.json`: first_seen / last_seen per job id
- `runs/<date>/`: raw board pull, candidates, decisions, copies of the public and private outputs, `sources.json`, `run-summary.md`

`private/`, `inbox/`, `_private_raw/`, `.cache/`, `.env`, and run files stay out of git.

## Public dataset schema (`data/jobs.json`)

The website should read `data/jobs.json` from the default branch. Top-level object:

| Field | Type | Notes |
| --- | --- | --- |
| `schema_version` | integer | Currently `1`. |
| `generated_at` | string | UTC timestamp, `YYYY-MM-DDTHH:MM:SSZ`. Left unchanged when the job set and meaningful fields did not change. |
| `run_date` | string | Pipeline date, `YYYY-MM-DD`. Left unchanged on a no-op run. |
| `count` | integer | Number of objects in `jobs`. |
| `categories` | string[] | Board categories, in display order: `marketing_engineering`, `growth_engineering`, `gtm_engineering`, `content_engineering`, `aeo_seo`, `growth_marketing`. |
| `jobs` | object[] | Included roles only. Sorted by `posted_at` then `company`, newest first. |

Each job object:

| Field | Type | Notes |
| --- | --- | --- |
| `id` | string | Stable id, `gcj_` plus a SHA-1 of normalized company + title. |
| `title` | string | Role title. |
| `company` | string | Company name. |
| `location` | string or null | Source location string. |
| `is_nyc` | boolean | `true` when any parsed city is New York (`New York`, `New York City`, `NYC`, `New York, NY`, and similar). |
| `cities` | string[] | Canonical city names in first-seen order. NYC aliases become `New York`. Empty when the location names no city. |
| `country` | string, string[], or null | ISO 3166-1 alpha-2. A string when every parsed place shares one country (`"US"`, `"GB"`). A sorted array when locations span countries (`["GB", "US"]`). `null` when no country can be determined, including a bare `"Remote"`. |
| `places` | object[] | Each location as `{ "city": string or null, "country": string or null }`, in source order. Use this to pair a city with its country. |
| `remote` | boolean | `true` only when `workplace` is `remote`. Hybrid roles are not remote. |
| `workplace` | string or null | `remote`, `hybrid`, `onsite`, or null. Source values such as `on-site` are normalized to `onsite`. |
| `apply_url` | string | Public posting URL. Tracking query params are stripped. |
| `source` | string | Where the public posting lives: `marketingengineer.jobs`, `ats:ashby`, `ats:greenhouse`, `ats:lever`, `ats:workday`, `ats:rippling`, or `company_site`. Never indicates email. |
| `source_url` | string or null | marketingengineer.jobs role page when `source` is `marketingengineer.jobs`; otherwise null. |
| `posted_at` | string or null | `YYYY-MM-DD` when known. |
| `first_seen` | string | First pipeline date this id appeared, `YYYY-MM-DD`. Kept stable across runs. |
| `last_seen` | string | Pipeline date of the last write that changed the public dataset, `YYYY-MM-DD`. |
| `category` | string | One of the `categories` values, or `other` if Jev and the title fallback both miss. |
| `salary` | object or null | `{ "min": number, "max": number, "currency": string, "period": string }` when known. `period` is usually `year`. |
| `employment_type` | string or null | `full_time`, `part_time`, `contract`, `internship`, or null. Source values such as `fulltime` are normalized to `full_time`. |
| `curated` | boolean | `true` when the role is listed on marketingengineer.jobs. |
| `status` | string | `live` when the posting was confirmed at the source; `listed_unverified` when the source check was unavailable. |

Example:

```json
{
  "schema_version": 1,
  "generated_at": "2026-12-22T10:19:36Z",
  "run_date": "2026-12-22",
  "count": 1,
  "categories": ["marketing_engineering", "growth_engineering", "gtm_engineering", "content_engineering", "aeo_seo", "growth_marketing"],
  "jobs": [{
    "id": "gcj_<sha1 of company+title>",
    "title": "Marketing Engineer",
    "company": "Stuut",
    "location": "New York, NY, US; San Francisco, US",
    "is_nyc": true,
    "cities": ["New York", "San Francisco"],
    "country": "US",
    "places": [{"city": "New York", "country": "US"}, {"city": "San Francisco", "country": "US"}],
    "remote": false,
    "workplace": "onsite",
    "apply_url": "https://jobs.ashbyhq.com/stuut-ai/ecaa4050-8296-4902-94d4-d7004540af3e/application",
    "source": "marketingengineer.jobs",
    "source_url": "https://marketingengineer.jobs/role/a8780add-4811-4d10-9267-dd5728aeba4f",
    "posted_at": "2026-11-19",
    "first_seen": "2026-12-22",
    "last_seen": "2026-12-22",
    "category": "marketing_engineering",
    "salary": {"min": 110000, "max": 150000, "currency": "USD", "period": "year"},
    "employment_type": "full_time",
    "curated": true,
    "status": "live"
  }]
}
```

## Privacy

- The public dataset never names where a role came from if it came by email. `source` says where the public posting lives.
- `privacy_check.py` fails the run if `data/jobs.json` has an email address, the words recruiter/inbox/gmail, any sender name or address from the private raw email dump, unexpected fields, a missing `apply_url`, a Product Marketing Engineer title, a RevOps title, or a Marketing Operations / GTM Strategy & Operations title.
- The bare words `email` / `e-mail` are allowed, so a role such as `Email Marketing Engineer` does not fail the daily Action. Actual addresses are rejected by the email-address regex.
- `private/`, `inbox/`, `_private_raw/`, `.cache/`, `.env`, and run files stay out of git.

## Scheduled runs

`.github/workflows/update-jobs.yml` runs the pipeline once a day and on `workflow_dispatch`. It is set for 01:17 UTC, and GitHub often starts it hours later. `build_dataset.py` rewrites `data/jobs.json` only when the job set or a meaningful job field changed. `generated_at`, `run_date`, and per-job `last_seen` are ignored in that comparison, so a no-op day does not create a commit. The workflow then commits `data/jobs.json` only when that file changed. It never commits `private/`, `inbox/`, or run files.

When `data/jobs.json` was committed, or when someone starts the run by hand, the workflow tries to `workflow_dispatch` `Growth-Circuit/growth-circuit`'s `deploy-production.yml` on `main`. That call uses the repository secret `GROWTH_CIRCUIT_DISPATCH_TOKEN2`, because the default `GITHUB_TOKEN` cannot dispatch a workflow in another repo. If the secret is absent, the step logs a skip and the jobs run still succeeds.

The repo owner has to add a repository secret named `TYPESAFE_API_KEY` (Settings -> Secrets and variables -> Actions). Scheduled runs cannot score jobs without it.

To let a jobs-dataset commit redeploy the site, add `GROWTH_CIRCUIT_DISPATCH_TOKEN2`: a token that can dispatch workflows on `Growth-Circuit/growth-circuit` (fine-grained: Actions Read and write on that repo). This repo does not store that token.

The workflow also needs permission to push to the default branch. If branch protection requires a pull request, or Actions is limited to read-only `GITHUB_TOKEN` permissions, the commit step will fail until that is allowed.

`inbox/recruiter_roles.json` is gitignored. A scheduled GitHub Actions checkout therefore has no inbox file unless a later step supplies one. Local or agent runs reuse the last inbox file unless an agent refreshes it by reading Gmail read-only.

When `private/state.json` is missing, the pipeline seeds `first_seen` from the previous `data/jobs.json` so a fresh checkout does not reset every job to the current run date.

Because `Growth-Circuit/jobs` is private, the growth-circuit site build needs either a read-only token for this repo or for this repo to be public. That choice is left to the repo owner.

## Known gaps

- Workday boards can't be expanded or checked from this environment (captcha).
- The inbox step is manual: the agent reads Gmail through the connector and updates `inbox/recruiter_roles.json`. A scheduled run needs that file refreshed, or it reuses the last one when the file is present.
- The committed `data/jobs.json` is the Dec 22, 2026 snapshot after enum, location, and review-rule cleanup (24 included jobs). A full re-run needs `TYPESAFE_API_KEY`.
