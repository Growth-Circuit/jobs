#!/usr/bin/env python3
"""Write a short markdown summary of one run. Usage: summarize.py runs/<date>"""
import json, os, sys
from collections import Counter
run = sys.argv[1]
src = json.load(open(os.path.join(run, 'sources.json')))
dec = json.load(open(os.path.join(run, 'decisions.json')))
pub = json.load(open(os.path.join(run, 'jobs.public.json')))
print(f"# Jobs pipeline run {os.path.basename(run)}\n")
print("## Sources\n")
print(f"- marketingengineer.jobs: {src['marketingengineer.jobs']['fetched']} listings")
for k, v in src['ats_boards'].items():
    print(f"- {k}: " + (f"{v.get('postings')} postings, {v.get('title_prefilter_kept')} kept by title prefilter" if v.get('status') == 'ok' else v.get('status')))
print(f"- recruiter inbox (private input): {src['recruiter_inbox']['entries']} roles")
print(f"- candidates: {src['candidates_before_dedupe']} before dedupe, {src['candidates_after_dedupe']} after\n")
c = Counter(d['decision'] for d in dec)
print("## Decisions\n")
print(f"- include {c['include']}, review {c['review']}, skip {c['skip']}")
print(f"- hard rules decided {sum(1 for d in dec if d['stage'] == 'hard_rule')}, Jev scored {sum(1 for d in dec if d['stage'] == 'jev')}")
print(f"- public dataset: {pub['count']} jobs\n")
print("## By origin and decision\n")
oc = Counter((d['origin'], d['decision']) for d in dec)
for o in ['board', 'ats', 'inbox']:
    print(f"- {o}: " + ', '.join(f"{k} {oc[(o, k)]}" for k in ['include', 'review', 'skip']))
print("\n## Included (public)\n")
for j in pub['jobs']:
    print(f"- {j['title']} @ {j['company']} ({j['category']}, {j['location'] or 'location n/a'}): {j['apply_url']}")
print("\n## Review\n")
for d in sorted([d for d in dec if d['decision'] == 'review'], key=lambda d: -(d.get('composite') or 0)):
    print(f"- {d['title']} @ {d.get('company') or 'company not named'} ({d.get('composite')}): {d['reason']}")
