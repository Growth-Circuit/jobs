#!/usr/bin/env python3
"""Growth Circuit jobs classifier, modeled on Growth-Circuit/newsletter-events/classify.py.

  1. Code hard rules first (Product Marketing Engineer -> skip; RevOps titles -> skip;
     Stuut Marketing Engineer -> include; closed at source -> skip; not-a-job postings -> skip;
     Marketing Operations and GTM Strategy & Operations titles -> review).
  2. Jev (TypeSafe System One) scores role fit and builder signal, plus Nouls for
     Product Marketing Engineer, sales/recruiting, pure engineering and closed postings,
     and a Choice for the board category.
  3. Code combines the scores into include / review / skip (weights + thresholds in rubric.json).
  4. Code overrides: a role with no public apply link can never be included publicly;
     curated marketingengineer.jobs listings that Jev would skip go to review instead
     (the board already vetted them); unverifiable listings that would be included go to review.

Usage: classify.py runs/<date>/candidates.json runs/<date>/decisions.json [--workers 6] [--no-cache]
Needs TYPESAFE_API_KEY in the environment. Jev answers are cached in .cache/jev_cache.json by
content hash so re-runs don't re-score unchanged listings.
"""
import json, os, re, sys, time, hashlib, argparse, requests
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
R = json.load(open(os.path.join(HERE, 'rubric.json')))
API = 'https://api.typesafe.ai/v1/systemone'
PUBLIC = os.path.join(HERE, 'data', 'jobs.json')
CACHE = os.path.join(HERE, '.cache', 'jev_cache.json')

def rx(key): return re.compile(R['hard_rules'][key], re.I)

def hard_rules(c):
    title = c.get('title') or ''
    if rx('product_marketing_engineer').search(title):
        return 'skip', 'hard skip: Product Marketing Engineer (chip/hardware archetype)'
    if rx('product_marketing_title').search(title) and not re.search(r'engineer', title, re.I):
        return 'skip', 'hard skip: product marketing role'
    if rx('revops_title').search(title):
        return 'skip', 'hard skip: RevOps role (Nick, Dec 22 2026: no RevOps on the board)'
    if rx('non_job').search(title):
        return 'skip', 'hard skip: not a specific open role'
    v = (c.get('verification') or {}).get('status')
    if v == 'closed':
        return 'skip', 'hard skip: closed at the source'
    if re.search(r'^stuut\b', c.get('company') or '', re.I) and rx('named_include_stuut_marketing_engineer').search(title.strip()):
        return 'include', 'hard include: Stuut Marketing Engineer (Nick approved, Dec 22 2026)'
    if rx('ops_review_title').search(title):
        return 'review', 'hard review: Marketing Operations / GTM Strategy & Operations (Nick has not decided; keep off the public board)'
    return None

def state(c):
    desc = (c.get('description') or '')[:3500]
    return {'job': {'title': c.get('title'), 'company': c.get('company'), 'location': c.get('location'),
                    'remote': c.get('remote'), 'department': c.get('department'),
                    'description': desc, 'responsibilities': (c.get('responsibilities') or [])[:12],
                    'requirements': (c.get('requirements') or [])[:12]},
            'board': R['board_definition']}

def questions():
    q = dict(R['questions']); q.update(R['category_question']); return q

def cache_key(c):
    return hashlib.sha1(json.dumps([R['model'], state(c), questions()], sort_keys=True).encode()).hexdigest()

def ask(c):
    body = {'model': R['model'], 'state': state(c), 'questions': questions()}
    for t in range(6):
        try:
            r = requests.post(API, json=body, headers={'Authorization': 'Bearer ' + os.environ['TYPESAFE_API_KEY']}, timeout=60)
            if r.status_code == 429 or r.status_code >= 500: time.sleep(3 * (t + 1)); continue
            if r.status_code >= 400: return {'error': f'http {r.status_code}: {r.text[:200]}'}
            return r.json()
        except requests.RequestException:
            time.sleep(2 * (t + 1))
    return {'error': 'failed after retries'}

def decide(c, resp):
    a = resp['answers']; P = R['policy']
    sc = {k: a[k]['score'] / (len(R['questions'][k]['criteria']) - 1) for k in ['me_fit', 'builder_signal']}
    conf = {k: a[k].get('confidence') for k in sc}
    nouls = {k: a[k]['noul'] for k in R['questions'] if R['questions'][k]['type'] == 'noul'}
    comp = sum(P['weights'][k] * sc[k] for k in sc)
    cat = a.get('category', {}).get('choice')
    flags = [k for k in ('product_marketing_engineer', 'sales_or_recruiting', 'pure_engineering', 'closed_or_not_job') if nouls.get(k, 0) >= P['noul_skip_at']]
    if flags:
        d, why = 'skip', 'jev flag: ' + ','.join(flags)
        if 'product_marketing_engineer' not in flags and max(nouls[f] for f in flags) < 0.85 and comp >= P['skip_below']:
            d, why = 'review', why + ' (borderline)'
    elif sc['me_fit'] < P['me_fit_floor']:
        d, why = 'skip', 'role fit too low'
    elif comp >= P['include_at'] and sc['me_fit'] >= P['include_me_fit_min']:
        d, why = 'include', 'composite'
    elif comp < P['skip_below']:
        d, why = 'skip', 'composite low'
    else:
        d, why = 'review', 'between thresholds'
    if d == 'include' and nouls.get('channel_execution', 0) >= P['channel_review_at']:
        d, why = 'review', 'channel execution rather than building (noul %.2f)' % nouls['channel_execution']
    if d != 'review' and (conf['me_fit'] or 1) < P['min_confidence'] and abs(comp - P['include_at']) < P['near_band']:
        d, why = 'review', why + ' (low confidence near include line)'
    return d, why, round(comp, 3), {k: round(v, 2) for k, v in sc.items()}, {k: round(v, 2) for k, v in nouls.items()}, cat

def title_category(t):
    t = (t or '').lower()
    if re.search(r'content\s+engineer|content\s+engineering|content\s+systems|ai\s+content', t): return 'content_engineering'
    if re.search(r'gtm|go[- ]to[- ]market|revops|revenue op', t): return 'gtm_engineering'
    if re.search(r'marketing engineer', t): return 'marketing_engineering'
    if re.search(r'growth engineer', t): return 'growth_engineering'
    if re.search(r'\bseo\b|\baeo\b|\bgeo\b|organic', t): return 'aeo_seo'
    if re.search(r'growth|demand', t): return 'growth_marketing'
    return 'other'

def post_rules(c, d, why):
    v = (c.get('verification') or {}).get('status')
    if c.get('no_public_link') and d in ('include', 'review'):
        return 'review', why + '; no public apply link (private email only): keep off public board'
    if d == 'skip' and c.get('curated') and v != 'closed' and not rx('product_marketing_engineer').search(c.get('title') or ''):
        return 'review', why + '; curated on marketingengineer.jobs, so review instead of skip'
    if d == 'include' and v == 'unverified' and not c.get('curated'):
        return 'review', why + '; listing could not be verified live at the source'
    if d == 'include' and v == 'unverified' and c.get('curated'):
        why = why + '; curated board listing, source check unavailable'
    return d, why

def published_ids(path=PUBLIC):
    if not os.path.exists(path): return set()
    return {j['id'] for j in json.load(open(path)).get('jobs') or []}

def keep_listed(c, d, why, listed):
    """Jev's answers move a little between runs. A borderline score doesn't take down a job that is still open."""
    if d == 'review' and c.get('id') in listed and (c.get('verification') or {}).get('status') in ('live', 'reposted'):
        return 'include', why + '; already on the board and still open'
    return d, why

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('inp'); ap.add_argument('out')
    ap.add_argument('--workers', type=int, default=6); ap.add_argument('--no-cache', action='store_true')
    a = ap.parse_args()
    if not os.environ.get('TYPESAFE_API_KEY'):
        raise SystemExit('TYPESAFE_API_KEY is not set')
    cands = json.load(open(a.inp))
    cache = {}
    if not a.no_cache and os.path.exists(CACHE):
        try:
            cache = json.load(open(CACHE))
        except json.JSONDecodeError:
            cache = {}
    listed = published_ids()
    out = []; todo = []
    for c in cands:
        hr = hard_rules(c)
        if hr: out.append({**c, 'decision': hr[0], 'reason': hr[1], 'stage': 'hard_rule', 'category': title_category(c.get('title'))})
        else: todo.append(c)
    print(f'{len(cands)} candidates, {len(out)} decided by hard rules, {len(todo)} to Jev', flush=True)
    need = [c for c in todo if cache_key(c) not in cache]
    with ThreadPoolExecutor(a.workers) as ex:
        for c, resp in zip(need, ex.map(ask, need)):
            if 'answers' in resp: cache[cache_key(c)] = resp
            else: c['_err'] = resp.get('error')
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump(cache, open(CACHE, 'w'))
    for c in todo:
        resp = cache.get(cache_key(c))
        if not resp:
            d, why = post_rules(c, 'review', 'jev error: ' + str(c.pop('_err', '')))
            out.append({**c, 'decision': d, 'reason': why, 'stage': 'jev', 'category': title_category(c.get('title'))}); continue
        try:
            d, why, comp, sc, nouls, cat = decide(c, resp)
        except (KeyError, TypeError, ZeroDivisionError) as e:
            d, why = post_rules(c, 'review', 'jev error: malformed response (' + type(e).__name__ + ')')
            out.append({**c, 'decision': d, 'reason': why, 'stage': 'jev', 'category': title_category(c.get('title'))}); continue
        d, why = keep_listed(c, d, why, listed)
        d2, why2 = post_rules(c, d, why)
        out.append({**c, 'decision': d2, 'reason': why2, 'jev_decision': d, 'composite': comp, 'scores': sc, 'nouls': nouls,
                    'category': cat if cat and cat != 'other' else title_category(c.get('title')),
                    'stage': 'jev', 'model': resp.get('model')})
    json.dump(out, open(a.out, 'w'), indent=1, ensure_ascii=False)
    from collections import Counter
    print(Counter(r['decision'] for r in out), 'jev calls:', len(need))

if __name__ == '__main__':
    main()
