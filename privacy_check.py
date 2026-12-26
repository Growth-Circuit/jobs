#!/usr/bin/env python3
"""Fail if the public dataset leaks private inbox data.

Checks data/jobs.json for: email addresses, the words recruiter/inbox/gmail, any recruiter
name or address found in the private raw email dump (if present), inbox refs, and any field
outside the public schema. Exit code 1 on any finding.

The bare words "email" / "e-mail" are allowed so a role such as "Email Marketing Engineer"
does not fail the daily run. Actual addresses are still rejected by the email-address regex.
Usage: privacy_check.py [data/jobs.json]
"""
import json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__))
R = json.load(open(os.path.join(HERE, 'rubric.json')))
ALLOWED = {'id', 'title', 'company', 'location', 'remote', 'workplace', 'apply_url', 'source', 'source_url',
           'posted_at', 'first_seen', 'last_seen', 'category', 'salary', 'employment_type', 'curated', 'status',
           'is_nyc', 'cities', 'country', 'places'}
TOP_LEVEL = {'schema_version', 'generated_at', 'run_date', 'count', 'categories', 'jobs'}
ALLOWED_SOURCES = {'marketingengineer.jobs', 'ats:ashby', 'ats:greenhouse', 'ats:lever', 'ats:workday', 'ats:rippling', 'company_site'}
REVOPS = re.compile(R['hard_rules']['revops_title'], re.I)
PME = re.compile(R['hard_rules']['product_marketing_engineer'], re.I)
OPS_REVIEW = re.compile(R['hard_rules']['ops_review_title'], re.I)
EMAIL_ADDR = re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+')

def inbox_identifiers():
    names, addrs = set(), set()
    raw = os.path.join(HERE, '_private_raw')
    if os.path.isdir(raw):
        for f in os.listdir(raw):
            if not f.endswith('.json'): continue
            try: msgs = json.load(open(os.path.join(raw, f)))
            except Exception: continue
            for m in msgs if isinstance(msgs, list) else []:
                fr = m.get('from') or ''
                mm = re.search(r'<([^>]+)>', fr)
                if mm: addrs.add(mm.group(1).lower())
                nm = re.sub(r'<[^>]*>|"', '', fr).strip()
                if nm and '@' not in nm and len(nm.split()) >= 2: names.add(nm.lower())
    return names, addrs

def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, 'data', 'jobs.json')
    txt = open(path).read(); low = txt.lower()
    d = json.loads(txt)
    problems = []
    extra_top = set(d) - TOP_LEVEL
    if extra_top: problems.append('unexpected top-level fields ' + str(sorted(extra_top)))
    if d.get('schema_version') != 1: problems.append('schema_version must be 1')
    jobs = d.get('jobs')
    if not isinstance(jobs, list): problems.append('jobs must be a list'); jobs = []
    if d.get('count') != len(jobs): problems.append('count does not match jobs length')
    for e in EMAIL_ADDR.findall(txt): problems.append('email address: ' + e)
    for w in ['recruiter', 'inbox', 'gmail']:
        if re.search(r'\b' + w + r'\b', low): problems.append('word present: ' + w)
    names, addrs = inbox_identifiers()
    for n in names:
        if n in low: problems.append('inbox sender name present: ' + n)
    for x in addrs:
        if x in low: problems.append('inbox sender address present')
    for j in jobs:
        extra = set(j) - ALLOWED
        if extra: problems.append(f"{j.get('id')}: unexpected fields {sorted(extra)}")
        if not j.get('apply_url') or not str(j['apply_url']).startswith('http'): problems.append(f"{j.get('id')}: missing public apply_url")
        title = j.get('title') or ''
        if PME.search(title): problems.append(f"{j.get('id')}: Product Marketing Engineer in public data")
        if REVOPS.search(title): problems.append(f"{j.get('id')}: RevOps role in public data")
        if OPS_REVIEW.search(title): problems.append(f"{j.get('id')}: Marketing Operations / GTM Strategy & Operations role in public data")
        if j.get('source') not in ALLOWED_SOURCES: problems.append(f"{j.get('id')}: unexpected source {j.get('source')!r}")
        if j.get('source') == 'recruiter_email': problems.append(f"{j.get('id')}: source names recruiter email")
    ids = [j['id'] for j in jobs]
    if len(ids) != len(set(ids)): problems.append('duplicate ids')
    if problems:
        print('PRIVACY CHECK FAILED'); [print(' -', p) for p in problems]; sys.exit(1)
    print(f'privacy check ok: {len(jobs)} public jobs, {len(names)} inbox sender names checked')

if __name__ == '__main__':
    main()
