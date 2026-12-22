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

## Sources

1. **marketingengineer.jobs**: GET https://www.marketingengineer.jobs/api/jobs (the feed behind the board the Marketing Engineer Job Post bot reads). Every listing is a candidate and is marked curated.
2. **ATS boards behind the apply links**: Ashby posting API (`https://api.ashbyhq.com/posting-api/job-board/<org>`), Greenhouse boards API (`https://boards-api.greenhouse.io/v1/boards/<board>/jobs`), Lever postings API, plus the ATS boards of companies named in recruiter emails. A cheap title prefilter (`rubric.hard_rules.prefilter_*`) drops unrelated postings before Jev.
   - The same ATS data checks that each listing is still live. A board listing whose apply link is dead is followed to a repost with the same company and title, or marked closed.
   - Workday: scripted requests from this environment get HTTP 429 with a captcha page, so Workday boards are not expanded and Workday listings stay `listed_unverified`. Rippling returns 403 to scripts.
3. **Recruiter emails in Nick's personal inbox** (read-only, through the Gmail connector): `inbox/recruiter_roles.json` lists company, role and a public apply link when one exists. It holds no recruiter names, addresses or email text. Roles with no public link never reach the public dataset.

## Classification

Hard rules (code): Product Marketing Engineer (and Senior/Principal variants) -> skip; product marketing manager/lead titles -> skip; closed at the source -> skip; talent pools / general applications -> skip; RevOps / Revenue Operations titles -> skip (Nick, Dec 22 2026); Stuut `"Marketing Engineer"` -> include (Nick approved, Dec 22 2026).

Jev (`rubric.json`, model `jev-1.16.0`): scores `me_fit` and `builder_signal` (5 levels each); Nouls for `product_marketing_engineer`, `sales_or_recruiting`, `pure_engineering`, `closed_or_not_job`, `channel_execution`; Choice for category.

Policy (code): composite = 0.7 `me_fit` + 0.3 `builder_signal`. Include at composite >= 0.62 with `me_fit` >= 0.6. Skip below 0.42 or `me_fit` < 0.3. Otherwise review. A skip-flag Noul >= 0.7 skips. An include whose `channel_execution` Noul is >= 0.6 goes to review.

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
| `generated_at` | string | UTC timestamp, `YYYY-MM-DDTHH:MM:SSZ`. |
| `run_date` | string | Pipeline date, `YYYY-MM-DD`. |
| `count` | integer | Number of objects in `jobs`. |
| `categories` | string[] | Board categories, in display order: `marketing_engineering`, `growth_engineering`, `gtm_engineering`, `aeo_seo`, `growth_marketing`. |
| `jobs` | object[] | Included roles only. Sorted by `posted_at` then `company`, newest first. |

Each job object:

| Field | Type | Notes |
| --- | --- | --- |
| `id` | string | Stable id, `gcj_` plus a SHA-1 of normalized company + title. |
| `title` | string | Role title. |
| `company` | string | Company name. |
| `location` | string or null | Source location string; not normalized across boards. |
| `remote` | boolean | Whether the source marks the role remote. |
| `workplace` | string or null | `remote`, `hybrid`, `onsite`, `on-site`, or null. |
| `apply_url` | string | Public posting URL. Tracking query params are stripped. |
| `source` | string | Where the public posting lives: `marketingengineer.jobs`, `ats:ashby`, `ats:greenhouse`, `ats:lever`, `ats:workday`, `ats:rippling`, or `company_site`. Never indicates email. |
| `source_url` | string or null | marketingengineer.jobs role page when `source` is `marketingengineer.jobs`; otherwise null. |
| `posted_at` | string or null | `YYYY-MM-DD` when known. |
| `first_seen` | string | First pipeline date this id appeared, `YYYY-MM-DD`. |
| `last_seen` | string | Most recent pipeline date this id appeared, `YYYY-MM-DD`. |
| `category` | string | One of the `categories` values, or `other` if Jev and the title fallback both miss. |
| `salary` | object or null | `{ "min": number, "max": number, "currency": string, "period": string }` when known. `period` is usually `year`. |
| `employment_type` | string or null | Source value, lowercased, e.g. `full_time` or `fulltime`. |
| `curated` | boolean | `true` when the role is listed on marketingengineer.jobs. |
| `status` | string | `live` when the posting was confirmed at the source; `listed_unverified` when the source check was unavailable. |

Example:

```json
{
  "schema_version": 1,
  "generated_at": "2026-12-22T10:19:36Z",
  "run_date": "2026-12-22",
  "count": 1,
  "categories": ["marketing_engineering", "growth_engineering", "gtm_engineering", "aeo_seo", "growth_marketing"],
  "jobs": [{
    "id": "gcj_<sha1 of company+title>",
    "title": "Marketing Engineer",
    "company": "Stuut",
    "location": "New York, NY, US; San Francisco, US",
    "remote": false,
    "workplace": "on-site",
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
- `privacy_check.py` fails the run if `data/jobs.json` has an email address, the words recruiter/inbox/email, any sender name or address from the private raw email dump, unexpected fields, a missing `apply_url`, a Product Marketing Engineer title, or a RevOps title.
- `private/`, `inbox/`, `_private_raw/`, `.cache/`, `.env`, and run files stay out of git.

## Scheduled runs

`.github/workflows/update-jobs.yml` runs the pipeline every day around 06:00 Europe/London and on `workflow_dispatch`. It commits `data/jobs.json` back to the default branch only when that file changed. It never commits `private/`, `inbox/`, or run files.

The repo owner has to add a repository secret named `TYPESAFE_API_KEY` (Settings -> Secrets and variables -> Actions). Scheduled runs cannot score jobs without it.

The workflow also needs permission to push to the default branch. If branch protection requires a pull request, or Actions is limited to read-only `GITHUB_TOKEN` permissions, the commit step will fail until that is allowed.

`inbox/recruiter_roles.json` is gitignored. A scheduled GitHub Actions checkout therefore has no inbox file unless a later step supplies one. Local or agent runs reuse the last inbox file unless an agent refreshes it by reading Gmail read-only.

When `private/state.json` is missing, the pipeline seeds `first_seen` from the previous `data/jobs.json` so a fresh checkout does not reset every job to the current run date.

## Known gaps

- Workday boards can't be expanded or checked from this environment (captcha).
- The inbox step is manual: the agent reads Gmail through the connector and updates `inbox/recruiter_roles.json`. A scheduled run needs that file refreshed, or it reuses the last one when the file is present.
- Location strings are not normalized across sources.
- The committed `data/jobs.json` is the Dec 22, 2026 run (26 included jobs). A full re-run needs `TYPESAFE_API_KEY`.
