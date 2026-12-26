#!/usr/bin/env python3
"""Fetch job candidates for the Growth Circuit /jobs board.

Sources
  1. marketingengineer.jobs  GET https://www.marketingengineer.jobs/api/jobs (the feed the
     Marketing Engineer Job Post bot reads).
  2. ATS boards behind that feed's apply links (Ashby posting API, Greenhouse boards API,
     Lever postings API, Workday CXS). Only titles matching rubric.hard_rules.prefilter_title
     are kept as candidates. Also verifies that each board listing is still live at the ATS,
     and follows reposts (same company + same title, new id).
  3. inbox/recruiter_roles.json  PRIVATE. Roles pulled read-only from Nick's personal inbox.
     Each entry names the company and role plus a public apply link if one was found.
     Never contains email text. Written by the agent, not by this script (Gmail is read
     through the connector, not from Python).

Output: runs/<date>/candidates.json, runs/<date>/sources.json
Usage: fetch_sources.py [--date YYYY-MM-DD]
"""
import json, os, re, time, hashlib, argparse, datetime, html
import requests
from urllib.parse import urlparse, parse_qs

HERE = os.path.dirname(os.path.abspath(__file__))
R = json.load(open(os.path.join(HERE, 'rubric.json')))
UA = {'User-Agent': 'Mozilla/5.0 (GrowthCircuit jobs pipeline)', 'Accept': 'application/json'}
BOARD_API = 'https://www.marketingengineer.jobs/api/jobs'
PREFILTER = re.compile(R['hard_rules']['prefilter_title'], re.I)
PRE_EXCL = re.compile(R['hard_rules']['prefilter_exclude_title'], re.I)
ENG = re.compile(r'software engineer|machine learning|backend|back-end|front-end|frontend|full ?stack|infrastructure|platform engineer|security engineer|data scientist|\bscientist\b|agent engineer', re.I)
ENG_NEEDS = re.compile(R['hard_rules']['prefilter_engineering_needs'], re.I)

def ats_prefilter(title):
    # Cheap title gate before Jev. Board and inbox listings skip this gate.
    if not PREFILTER.search(title) or PRE_EXCL.search(title): return False
    if ENG.search(title) and not ENG_NEEDS.search(title): return False
    return True
S = requests.Session(); S.headers.update(UA)

def get(url, **kw):
    for t in range(3):
        try:
            r = S.get(url, timeout=30, **kw)
            if r.status_code in (429, 500, 502, 503, 504): time.sleep(2 * (t + 1)); continue
            return r
        except requests.RequestException:
            time.sleep(2 * (t + 1))
    return None

def strip_html(s):
    s = html.unescape(s or '')
    s = re.sub(r'<(br|/p|/li|/h\d)[^>]*>', '\n', s)
    return re.sub(r'\s+\n', '\n', re.sub(r'<[^>]+>', ' ', s)).strip()

def norm_title(t): return re.sub(r'[^a-z0-9]+', ' ', (t or '').lower()).strip()
def norm_co(c): return re.sub(r'[^a-z0-9]+', '', (c or '').lower().replace('inc', ''))

# ---------------------------------------------------------------- ATS detection
GH_HOSTS = {'careers.toasttab.com': 'toast'}  # custom Greenhouse career sites

def detect_ats(url):
    """Return dict(ats, board, job_id) or None."""
    if not url: return None
    u = urlparse(url); host = u.netloc.lower(); parts = [p for p in u.path.split('/') if p]
    q = parse_qs(u.query)
    if 'ashbyhq.com' in host and len(parts) >= 2:
        return {'ats': 'ashby', 'board': parts[0], 'job_id': parts[1]}
    if 'greenhouse.io' in host:
        board = q.get('for', [None])[0] or (parts[0] if parts else None)
        jid = q.get('gh_jid', [None])[0] or (parts[parts.index('jobs') + 1] if 'jobs' in parts and len(parts) > parts.index('jobs') + 1 else None)
        if board: return {'ats': 'greenhouse', 'board': board, 'job_id': jid}
    if host in GH_HOSTS:
        return {'ats': 'greenhouse', 'board': GH_HOSTS[host], 'job_id': q.get('gh_jid', [None])[0]}
    if 'lever.co' in host and parts:
        return {'ats': 'lever', 'board': parts[0], 'job_id': parts[1] if len(parts) > 1 else None}
    m = re.match(r'([^.]+)\.(wd\d+)\.myworkdayjobs\.com', host)
    if m:
        site = parts[0] if parts and not parts[0].startswith('job') and not re.match(r'^[a-z]{2}-[A-Z]{2}$', parts[0]) else None
        return {'ats': 'workday', 'board': f'{m.group(1)}/{site}' if site else m.group(1), 'job_id': parts[-1] if parts else None,
                'host': host, 'path': u.path}
    if 'rippling.com' in host:
        return {'ats': 'rippling', 'board': parts[1] if len(parts) > 1 else None, 'job_id': parts[-2] if len(parts) > 2 else None}
    return {'ats': 'company_site', 'board': host, 'job_id': None}

_board_cache = {}
def ats_board(ats, board):
    """List postings on an ATS board. Returns (status, [normalized postings])."""
    key = (ats, board)
    if key in _board_cache: return _board_cache[key]
    out = []
    status = 'ok'
    try:
        if ats == 'ashby':
            r = get(f'https://api.ashbyhq.com/posting-api/job-board/{board}?includeCompensation=true')
            if r is None or r.status_code != 200: status = f'http_{getattr(r, "status_code", "error")}'
            else:
                for j in r.json().get('jobs', []):
                    if j.get('isListed') is False: continue
                    comp = (j.get('compensation') or {}).get('scrapeableCompensationSalarySummary')
                    locs = [j.get('location')] + [s.get('location') for s in j.get('secondaryLocations') or []]
                    out.append({'id': j['id'], 'title': j['title'].strip(), 'location': '; '.join(x for x in locs if x),
                                'remote': bool(j.get('isRemote')) or (j.get('workplaceType') == 'Remote'),
                                'workplace': (j.get('workplaceType') or '').lower() or None,
                                'apply_url': j.get('jobUrl'), 'posted_at': j.get('publishedAt'),
                                'department': j.get('department'), 'team': j.get('team'),
                                'employment_type': j.get('employmentType'), 'salary_text': comp,
                                'description': j.get('descriptionPlain') or strip_html(j.get('descriptionHtml'))})
        elif ats == 'greenhouse':
            r = get(f'https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true')
            if r is None or r.status_code != 200: status = f'http_{getattr(r, "status_code", "error")}'
            else:
                for j in r.json().get('jobs', []):
                    loc = (j.get('location') or {}).get('name')
                    out.append({'id': str(j['id']), 'title': j['title'].strip(), 'location': loc,
                                'remote': bool(loc and 'remote' in loc.lower()), 'workplace': None,
                                'apply_url': j.get('absolute_url'), 'posted_at': j.get('first_published') or j.get('updated_at'),
                                'department': ', '.join(d['name'] for d in j.get('departments') or []), 'team': None,
                                'employment_type': None, 'salary_text': None,
                                'description': strip_html(j.get('content'))})
        elif ats == 'lever':
            r = get(f'https://api.lever.co/v0/postings/{board}?mode=json')
            if r is None or r.status_code != 200: status = f'http_{getattr(r, "status_code", "error")}'
            else:
                for j in r.json():
                    c = j.get('categories') or {}
                    sr = j.get('salaryRange') or {}
                    out.append({'id': j['id'], 'title': j['text'].strip(), 'location': c.get('location'),
                                'remote': (j.get('workplaceType') == 'remote'), 'workplace': j.get('workplaceType'),
                                'apply_url': j.get('hostedUrl'),
                                'posted_at': datetime.datetime.fromtimestamp(j['createdAt'] / 1000, datetime.timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z') if j.get('createdAt') else None,
                                'department': c.get('department'), 'team': c.get('team'), 'employment_type': c.get('commitment'),
                                'salary_text': f"{sr.get('currency', '')} {sr.get('min', '')}-{sr.get('max', '')}".strip() if sr else None,
                                'description': (j.get('descriptionPlain') or '') + '\n' + '\n'.join(strip_html(l.get('content')) for l in j.get('lists') or [])})
        elif ats == 'workday':
            status = 'unsupported_listing'  # handled per job below
        else:
            status = 'no_public_api'
    except Exception as e:
        status = 'error:' + type(e).__name__
    _board_cache[key] = (status, out)
    return status, out

def workday_job(det):
    """Workday CXS job detail. Returns ('live'|'closed'|'unverified', posting|None)."""
    tenant = det['board'].split('/')[0]
    site = det['board'].split('/')[1] if '/' in det['board'] else None
    if not site: return 'unverified', None
    url = f"https://{det['host']}/wday/cxs/{tenant}/{site}{det['path']}"
    try:
        r = S.get(url, timeout=30)
    except requests.RequestException:
        return 'unverified', None
    if r.status_code == 404: return 'closed', None
    if r.status_code != 200 or 'json' not in r.headers.get('content-type', ''): return 'unverified', None
    j = r.json().get('jobPostingInfo') or {}
    return 'live', {'title': j.get('title'), 'location': j.get('location'), 'remote': bool(j.get('remoteType') and 'remote' in j['remoteType'].lower()),
                    'description': strip_html(j.get('jobDescription')), 'posted_at': j.get('startDate')}

def page_status(url):
    """Generic liveness for company career pages. Returns live|closed|unverified."""
    try:
        r = S.get(url, timeout=30, allow_redirects=True, headers={'Accept': 'text/html'})
    except requests.RequestException:
        return 'unverified'
    if r.status_code in (404, 410): return 'closed'
    if r.status_code != 200: return 'unverified'
    t = re.search(r'<title>([^<]*)</title>', r.text, re.I)
    if t and re.search(r'not found|no longer|closed', t.group(1), re.I): return 'closed'
    return 'live'

# ---------------------------------------------------------------- helpers
def cid(*parts):
    return hashlib.sha1('|'.join(p or '' for p in parts).encode()).hexdigest()[:12]

def loc_from_board(j):
    l = j.get('location') or {}
    bits = [l.get('city'), (l.get('region') or '').split('-')[-1] if l.get('region') else None, l.get('country')]
    s = ', '.join(b for b in bits if b)
    extra = [', '.join(x for x in [a.get('city'), a.get('country')] if x) for a in j.get('additionalLocations') or []]
    if extra: s = '; '.join([s] + extra) if s else '; '.join(extra)
    if not s and l.get('remote'): s = 'Remote'
    return s

def salary_from_board(j):
    s = j.get('salary')
    if not s: return None
    return {'min': s.get('min'), 'max': s.get('max'), 'currency': s.get('currency'), 'period': (s.get('period') or '').lower() or None}

def salary_from_text(t):
    if not t: return None
    nums = [float(n.replace(',', '')) * (1000 if k else 1) for n, k in re.findall(r'\$\s*([\d,.]+)\s*([kK]?)', t)]
    nums = [n for n in nums if n >= 10000]
    if len(nums) >= 2: return {'min': int(min(nums[:2])), 'max': int(max(nums[:2])), 'currency': 'USD' if '$' in t else None, 'period': 'year'}
    return None

def published_boards(path):
    """ATS boards behind the jobs already on the public board, as {(ats, board): company}."""
    if not os.path.exists(path): return {}
    out = {}
    for j in json.load(open(path)).get('jobs') or []:
        det = detect_ats(j.get('apply_url'))
        if det and det['ats'] in ('ashby', 'greenhouse', 'lever') and det.get('board'):
            out.setdefault((det['ats'], det['board']), j.get('company'))
    return out

# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--date', default=datetime.date.today().isoformat())
    a = ap.parse_args()
    run = os.path.join(HERE, 'runs', a.date); os.makedirs(run, exist_ok=True)
    stats = {}; cands = []

    # 1. marketingengineer.jobs
    r = get(BOARD_API)
    if r is None:
        raise SystemExit('failed to fetch marketingengineer.jobs after retries')
    r.raise_for_status()
    payload = r.json()
    board = payload['jobs'] if isinstance(payload, dict) else payload
    if not isinstance(board, list):
        raise SystemExit('marketingengineer.jobs returned an unexpected payload')
    json.dump(board, open(os.path.join(run, 'raw_marketingengineer_jobs.json'), 'w'), indent=1, ensure_ascii=False)
    stats['marketingengineer.jobs'] = {'fetched': len(board)}

    ats_boards = {}
    for j in board:
        co = (j.get('company') or {}).get('name')
        det = detect_ats(j.get('applyUrl'))
        c = {'title': j['title'].strip(), 'company': co, 'location': loc_from_board(j),
             'remote': (j.get('workplaceType') == 'REMOTE') or bool((j.get('location') or {}).get('remote')),
             'workplace': (j.get('workplaceType') or '').lower().replace('_', '-') or None,
             'apply_url': j.get('applyUrl'), 'source': 'marketingengineer.jobs',
             'source_url': f"https://marketingengineer.jobs/role/{j['id']}", 'posted_at': j.get('createdAt'),
             'salary': salary_from_board(j), 'employment_type': (j.get('employmentType') or '').lower() or None,
             'board_role': j.get('role'), 'tags': j.get('tags') or [],
             'description': j.get('description') or '', 'responsibilities': j.get('responsibilities') or [],
             'requirements': j.get('requirements') or [], 'ats': det['ats'] if det else None,
             'origin': 'board', 'curated': True}
        # verify at the ATS / source
        v = {'status': 'unverified', 'method': None}
        if det and det['ats'] in ('ashby', 'greenhouse', 'lever'):
            st, posts = ats_board(det['ats'], det['board'])
            ats_boards[(det['ats'], det['board'])] = co
            if st == 'ok':
                hit = next((p for p in posts if p['id'].lower() == (det['job_id'] or '').lower()), None)
                if hit: v = {'status': 'live', 'method': f"{det['ats']} board"}
                else:
                    repost = next((p for p in posts if norm_title(p['title']) == norm_title(c['title'])), None)
                    if repost:
                        v = {'status': 'reposted', 'method': f"{det['ats']} board", 'old_apply_url': c['apply_url']}
                        c['apply_url'] = repost['apply_url']; c['posted_at'] = repost.get('posted_at') or c['posted_at']
                    else:
                        v = {'status': 'closed', 'method': f"{det['ats']} board"}
            else:
                v = {'status': 'unverified', 'method': f"{det['ats']} board {st}"}
        elif det and det['ats'] == 'workday':
            s, post = workday_job(det)
            v = {'status': s, 'method': 'workday cxs'}
            ats_boards[('workday', det['board'])] = co
        elif det:
            v = {'status': page_status(c['apply_url']), 'method': f"{det['ats']} page"}
        c['verification'] = v
        cands.append(c)

    # 2. ATS boards behind the apply links (+ boards of inbox companies, added below)
    inbox_path = os.path.join(HERE, 'inbox', 'recruiter_roles.json')
    inbox = []
    if os.path.exists(inbox_path):
        inbox = json.load(open(inbox_path))
        if not isinstance(inbox, list):
            raise SystemExit('inbox/recruiter_roles.json must be a JSON list')
    for e in inbox:
        hint = e.get('ats_hint')
        det = hint if isinstance(hint, dict) else detect_ats(e.get('public_apply_url'))
        if det and det.get('ats') in ('ashby', 'greenhouse', 'lever') and det.get('board'):
            ats_boards.setdefault((det['ats'], det['board']), e.get('company'))

    # Scheduled runs have no inbox file, so also check the boards of jobs we already list.
    seen = {(a, b.lower()) for a, b in ats_boards}
    for (ats, b), co in published_boards(os.path.join(HERE, 'data', 'jobs.json')).items():
        if (ats, b.lower()) not in seen: ats_boards[(ats, b)] = co

    ats_counts = {}
    for (ats, b), co in sorted(ats_boards.items()):
        if ats == 'workday':
            ats_counts[f'{ats}:{b}'] = {'status': 'skipped: Workday blocks scripted listing requests from this box (HTTP 429 captcha)'}
            continue
        st, posts = ats_board(ats, b)
        kept = [p for p in posts if ats_prefilter(p['title'])]
        ats_counts[f'{ats}:{b}'] = {'status': st, 'postings': len(posts), 'title_prefilter_kept': len(kept)}
        for p in kept:
            cands.append({'title': p['title'], 'company': co, 'location': p.get('location'), 'remote': p.get('remote'),
                          'workplace': p.get('workplace'), 'apply_url': p['apply_url'], 'source': f'ats:{ats}',
                          'source_url': f'ats:{ats}:{b}', 'posted_at': p.get('posted_at'),
                          'salary': salary_from_text(p.get('salary_text')), 'salary_text': p.get('salary_text'),
                          'employment_type': (p.get('employment_type') or '').lower() or None,
                          'department': p.get('department'), 'team': p.get('team'),
                          'description': p.get('description') or '', 'responsibilities': [], 'requirements': [],
                          'ats': ats, 'origin': 'ats', 'curated': False,
                          'verification': {'status': 'live', 'method': f'{ats} board'}})
    stats['ats_boards'] = ats_counts

    # 3. recruiter inbox (private input)
    inbox_n = 0
    for e in inbox:
        inbox_n += 1
        pub = e.get('public_apply_url')
        c = {'title': e['title'], 'company': e.get('company'), 'location': e.get('location'), 'remote': e.get('remote'),
             'workplace': e.get('workplace'), 'apply_url': pub, 'source': 'recruiter_email', 'source_url': None,
             'posted_at': None, 'email_received': e.get('received'), 'salary': None, 'employment_type': None,
             'description': '', 'responsibilities': [], 'requirements': [], 'origin': 'inbox', 'curated': False,
             'inbox_ref': e.get('ref'), 'private_note': e.get('note'), 'no_public_link': not pub}
        det = detect_ats(pub) if pub else None
        c['ats'] = det['ats'] if det else None
        v = {'status': 'no_public_link', 'method': None}
        if det and det['ats'] in ('ashby', 'greenhouse', 'lever'):
            st, posts = ats_board(det['ats'], det['board'])
            hit = next((p for p in posts if p['id'].lower() == (det['job_id'] or '').lower()), None) if st == 'ok' else None
            if hit:
                v = {'status': 'live', 'method': f"{det['ats']} board"}
                # public posting text is fine to use; email text is never used
                c.update({'title': hit['title'], 'location': hit.get('location') or c['location'], 'remote': hit.get('remote'),
                          'workplace': hit.get('workplace') or c['workplace'], 'posted_at': hit.get('posted_at'),
                          'description': hit.get('description') or '', 'salary': salary_from_text(hit.get('salary_text'))})
            elif st == 'ok':
                v = {'status': 'closed', 'method': f"{det['ats']} board"}
        elif pub:
            v = {'status': page_status(pub), 'method': 'page'}
        c['verification'] = v
        cands.append(c)
    stats['recruiter_inbox'] = {'entries': inbox_n, 'input': 'inbox/recruiter_roles.json' if inbox else None}

    # dedupe: same apply_url, or same company+title. Prefer board > ats > inbox; merge source list.
    order = {'board': 0, 'ats': 1, 'inbox': 2}
    cands.sort(key=lambda c: order[c['origin']])
    merged = []; by_url = {}; by_ct = {}
    for c in cands:
        u = (c.get('apply_url') or '').split('?')[0].rstrip('/').replace('/application', '').lower() or None
        ct = (norm_co(c.get('company')), norm_title(c['title']))
        tgt = (by_url.get(u) if u else None) or by_ct.get(ct)
        if tgt is not None:
            m = merged[tgt]
            srcs = m.setdefault('also_seen_in', [])
            if c['source'] not in srcs and c['source'] != m['source'] and c['source'] != 'recruiter_email': srcs.append(c['source'])
            if c['origin'] == 'inbox': m['inbox_ref'] = c.get('inbox_ref'); m['seen_in_inbox'] = True
            if c['origin'] == 'board': m['curated'] = True
            continue
        c['also_seen_in'] = []
        idx = len(merged); merged.append(c)
        if u: by_url[u] = idx
        by_ct[ct] = idx
    for c in merged:
        c['id'] = 'gcj_' + cid(norm_co(c.get('company')), norm_title(c['title']))
    stats['candidates_before_dedupe'] = len(cands); stats['candidates_after_dedupe'] = len(merged)
    json.dump(merged, open(os.path.join(run, 'candidates.json'), 'w'), indent=1, ensure_ascii=False)
    json.dump(stats, open(os.path.join(run, 'sources.json'), 'w'), indent=1)
    print(json.dumps(stats, indent=1))

if __name__ == '__main__':
    main()
