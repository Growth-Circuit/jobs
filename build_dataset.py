#!/usr/bin/env python3
"""Turn decisions into the public dataset and the private review file.

Public : data/jobs.json          only decision == include, with a public apply link, not closed
Private: private/review.json     review + skip, with scores, reasons, and inbox refs
         private/state.json      first_seen / last_seen per job id

Usage: build_dataset.py runs/<date>/decisions.json [--date YYYY-MM-DD]
"""
import json, os, argparse, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(HERE, 'data', 'jobs.json')
PRIVATE = os.path.join(HERE, 'private', 'review.json')
STATE = os.path.join(HERE, 'private', 'state.json')

PUBLIC_FIELDS = ['id', 'title', 'company', 'location', 'remote', 'workplace', 'apply_url', 'source',
                 'source_url', 'posted_at', 'first_seen', 'last_seen', 'category', 'salary',
                 'employment_type', 'curated', 'status']

def public_source(c):
    # Never say a role came from email. Use where the public posting lives.
    if c.get('source') == 'marketingengineer.jobs': return 'marketingengineer.jobs'
    if c.get('ats') in ('ashby', 'greenhouse', 'lever', 'workday', 'rippling'): return 'ats:' + c['ats']
    return 'company_site'

def load_state():
    # private/state.json is local. On a fresh checkout, seed first_seen from the last public dataset
    # so scheduled runs do not reset every job to today.
    if os.path.exists(STATE):
        return json.load(open(STATE))
    state = {}
    if os.path.exists(PUBLIC):
        prev = json.load(open(PUBLIC))
        for j in prev.get('jobs') or []:
            if j.get('id') and j.get('first_seen'):
                state[j['id']] = {'first_seen': j['first_seen'], 'last_seen': j.get('last_seen')}
    return state

def clean_apply(u):
    if not u: return u
    # strip tracking params, keep ids such as gh_jid
    from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse
    p = urlparse(u)
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith('utm_') and k.lower() not in ('ref', 'source', 'gh_src')]
    return urlunparse(p._replace(query=urlencode(q)))

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('inp'); ap.add_argument('--date', default=datetime.date.today().isoformat())
    a = ap.parse_args()
    dec = json.load(open(a.inp))
    state = load_state()
    now = datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')
    today = a.date
    pub = []; priv = []
    for c in dec:
        st = state.setdefault(c['id'], {'first_seen': today})
        st['last_seen'] = today
        d = c['decision']
        public_ok = d == 'include' and c.get('apply_url') and not c.get('no_public_link') and (c.get('verification') or {}).get('status') != 'closed'
        if public_ok:
            v = (c.get('verification') or {}).get('status')
            row = {'id': c['id'], 'title': c['title'], 'company': c.get('company'), 'location': c.get('location'),
                   'remote': c.get('remote'), 'workplace': c.get('workplace'), 'apply_url': clean_apply(c.get('apply_url')),
                   'source': public_source(c),
                   'source_url': c.get('source_url') if c.get('source') == 'marketingengineer.jobs' else None,
                   'posted_at': (c.get('posted_at') or '')[:10] or None,
                   'first_seen': st['first_seen'], 'last_seen': st['last_seen'],
                   'category': c.get('category'), 'salary': c.get('salary'), 'employment_type': c.get('employment_type'),
                   'curated': bool(c.get('curated')),
                   'status': 'live' if v in ('live', 'reposted') else 'listed_unverified'}
            pub.append({k: row[k] for k in PUBLIC_FIELDS})
        else:
            row = {k: c.get(k) for k in ['id', 'title', 'company', 'location', 'remote', 'apply_url', 'source', 'origin',
                                         'decision', 'reason', 'stage', 'composite', 'scores', 'nouls', 'category',
                                         'verification', 'also_seen_in', 'inbox_ref', 'private_note', 'no_public_link', 'curated']}
            if d == 'include':
                row['decision'] = 'review'; row['reason'] = (c.get('reason') or '') + '; held back from public dataset (no public apply link)'
            priv.append(row)
    pub.sort(key=lambda r: (r['posted_at'] or '', r['company'] or ''), reverse=True)
    order = {'review': 0, 'skip': 1}
    priv.sort(key=lambda r: (order.get(r['decision'], 2), -(r.get('composite') or 0)))
    os.makedirs(os.path.dirname(PUBLIC), exist_ok=True); os.makedirs(os.path.dirname(PRIVATE), exist_ok=True)
    json.dump({'schema_version': 1, 'generated_at': now, 'run_date': today, 'count': len(pub),
               'categories': ['marketing_engineering', 'growth_engineering', 'gtm_engineering', 'aeo_seo', 'growth_marketing'],
               'jobs': pub}, open(PUBLIC, 'w'), indent=1, ensure_ascii=False)
    from collections import Counter
    counts = Counter(c['decision'] for c in dec)
    json.dump({'generated_at': now, 'run_date': today, 'decision_counts': counts,
               'public_count': len(pub), 'items': priv}, open(PRIVATE, 'w'), indent=1, ensure_ascii=False)
    json.dump(state, open(STATE, 'w'), indent=1)
    print('public', len(pub), 'private', len(priv), dict(counts))

if __name__ == '__main__':
    main()
