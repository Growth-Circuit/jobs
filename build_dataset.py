#!/usr/bin/env python3
"""Turn decisions into the public dataset and the private review file.

Public : data/jobs.json          only decision == include, with a public apply link, not closed
Private: private/review.json     review + skip, with scores, reasons, and inbox refs
         private/state.json      first_seen / last_seen per job id

Public rows are normalized before write:
  workplace        remote | hybrid | onsite | null
  employment_type  full_time | part_time | contract | internship | null
  remote           true only when workplace == "remote"
  is_nyc           true when any parsed city is New York
  cities           canonical city names, first-seen order
  country          ISO 3166-1 alpha-2 string if one country, sorted array if several, else null
  places           each parsed location as {city, country}, so a city keeps its own country

data/jobs.json is rewritten only when the job set or a meaningful field changed.
generated_at, run_date, and per-job last_seen are ignored in that comparison so a no-op
daily run does not dirty the file. first_seen stays the first date the id appeared.

Usage: build_dataset.py runs/<date>/decisions.json [--date YYYY-MM-DD]
"""
import json, os, re, argparse, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(HERE, 'data', 'jobs.json')
PRIVATE = os.path.join(HERE, 'private', 'review.json')
STATE = os.path.join(HERE, 'private', 'state.json')

CATEGORIES = ['marketing_engineering', 'growth_engineering', 'gtm_engineering',
              'content_engineering', 'aeo_seo', 'growth_marketing']

PUBLIC_FIELDS = ['id', 'title', 'company', 'location', 'remote', 'workplace', 'apply_url', 'source',
                 'source_url', 'posted_at', 'first_seen', 'last_seen', 'category', 'salary',
                 'employment_type', 'curated', 'status', 'is_nyc', 'cities', 'country', 'places']

WORKPLACE_MAP = {
    'remote': 'remote',
    'hybrid': 'hybrid',
    'onsite': 'onsite',
    'on-site': 'onsite',
    'on_site': 'onsite',
    'on site': 'onsite',
    'office': 'onsite',
    'in-office': 'onsite',
    'in office': 'onsite',
}
EMPLOYMENT_MAP = {
    'full_time': 'full_time',
    'full-time': 'full_time',
    'fulltime': 'full_time',
    'full time': 'full_time',
    'ft': 'full_time',
    'part_time': 'part_time',
    'part-time': 'part_time',
    'parttime': 'part_time',
    'part time': 'part_time',
    'pt': 'part_time',
    'contract': 'contract',
    'contractor': 'contract',
    'temporary': 'contract',
    'temp': 'contract',
    'internship': 'internship',
    'intern': 'internship',
}

US_STATE_CODES = {
    'al', 'ak', 'az', 'ar', 'ca', 'co', 'ct', 'de', 'dc', 'fl', 'ga', 'hi', 'ia', 'id', 'il',
    'in', 'ks', 'ky', 'la', 'ma', 'md', 'me', 'mi', 'mn', 'mo', 'ms', 'mt', 'nc', 'nd', 'ne',
    'nh', 'nj', 'nm', 'nv', 'ny', 'oh', 'ok', 'or', 'pa', 'ri', 'sc', 'sd', 'tn', 'tx', 'ut',
    'va', 'vt', 'wa', 'wi', 'wv', 'wy',
}
US_STATE_NAMES = {
    'alabama', 'alaska', 'arizona', 'arkansas', 'california', 'colorado', 'connecticut',
    'delaware', 'district of columbia', 'florida', 'georgia', 'hawaii', 'idaho', 'illinois',
    'indiana', 'iowa', 'kansas', 'kentucky', 'louisiana', 'maine', 'maryland', 'massachusetts',
    'michigan', 'minnesota', 'mississippi', 'missouri', 'montana', 'nebraska', 'nevada',
    'new hampshire', 'new jersey', 'new mexico', 'new york', 'north carolina', 'north dakota',
    'ohio', 'oklahoma', 'oregon', 'pennsylvania', 'rhode island', 'south carolina',
    'south dakota', 'tennessee', 'texas', 'utah', 'vermont', 'virginia', 'washington',
    'west virginia', 'wisconsin', 'wyoming',
}
COUNTRY_ALIASES = {
    'us': 'US', 'usa': 'US', 'u.s.': 'US', 'u.s.a.': 'US', 'united states': 'US',
    'united states of america': 'US',
    'gb': 'GB', 'uk': 'GB', 'u.k.': 'GB', 'united kingdom': 'GB', 'great britain': 'GB',
    'england': 'GB', 'scotland': 'GB', 'wales': 'GB', 'northern ireland': 'GB',
    'in': 'IN', 'india': 'IN',
    'se': 'SE', 'sweden': 'SE',
    'ca': 'CA', 'canada': 'CA',
    'de': 'DE', 'germany': 'DE',
    'fr': 'FR', 'france': 'FR',
    'nl': 'NL', 'netherlands': 'NL',
    'ie': 'IE', 'ireland': 'IE',
    'au': 'AU', 'australia': 'AU',
    'sg': 'SG', 'singapore': 'SG',
}
CITY_ALIASES = {
    'new york': 'New York',
    'new york city': 'New York',
    'nyc': 'New York',
    'san francisco': 'San Francisco',
    'sf': 'San Francisco',
    'london': 'London',
    'stockholm': 'Stockholm',
    'mumbai': 'Mumbai',
    'bombay': 'Mumbai',
    'tempe': 'Tempe',
    'san mateo': 'San Mateo',
}
CITY_COUNTRY = {
    'New York': 'US',
    'San Francisco': 'US',
    'San Mateo': 'US',
    'Tempe': 'US',
    'London': 'GB',
    'Stockholm': 'SE',
    'Mumbai': 'IN',
}
INDIA_HINTS = {'mumbai', 'bombay', 'mh', 'maharashtra', 'delhi', 'bengaluru', 'bangalore', 'india', 'in'}
CANADA_HINTS = {'canada', 'ontario', 'quebec', 'british columbia', 'toronto', 'vancouver', 'montreal'}
NON_CITY = {
    'remote', 'hybrid', 'onsite', 'on-site', 'on site', 'office', 'anywhere',
    'worldwide', 'global', 'emea', 'apac', 'latam', 'eu', 'europe',
}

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

def _norm_key(value):
    return re.sub(r'\s+', ' ', str(value or '').strip().lower().replace('_', ' '))

def normalize_workplace(value, remote_flag=None):
    key = _norm_key(value).replace('-', ' ')
    mapped = WORKPLACE_MAP.get(_norm_key(value)) or WORKPLACE_MAP.get(key) or WORKPLACE_MAP.get(key.replace(' ', '-'))
    if mapped: return mapped
    if not value and remote_flag is True: return 'remote'
    return None

def normalize_employment_type(value):
    if value is None or value == '': return None
    key = _norm_key(value)
    return EMPLOYMENT_MAP.get(key) or EMPLOYMENT_MAP.get(key.replace(' ', '_')) or EMPLOYMENT_MAP.get(key.replace(' ', ''))

def _canonical_city(token):
    key = re.sub(r'\s+', ' ', (token or '').strip().lower())
    if not key or key in NON_CITY: return None
    if key in CITY_ALIASES: return CITY_ALIASES[key]
    if key in US_STATE_NAMES or key in COUNTRY_ALIASES: return None
    if re.fullmatch(r'[a-z]{2,3}', key) and (key in US_STATE_CODES or key in COUNTRY_ALIASES):
        return None
    return token.strip()

def _infer_country(tokens, city):
    keys = [re.sub(r'\s+', ' ', t.strip().lower()) for t in tokens]
    joined = ' '.join(keys)
    last = keys[-1] if keys else ''
    if last in COUNTRY_ALIASES and last not in US_STATE_CODES:
        return COUNTRY_ALIASES[last]
    if last in US_STATE_NAMES:
        return 'US'
    if last == 'in':
        if city == 'Mumbai' or any(k in INDIA_HINTS - {'in'} for k in keys):
            return 'IN'
        return 'US'
    if last == 'ca':
        if any(k in CANADA_HINTS for k in keys) or 'canada' in joined:
            return 'CA'
        return 'US'
    if last in US_STATE_CODES:
        return 'US'
    if last in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[last]
    for key in keys:
        if key in US_STATE_NAMES:
            return 'US'
        if key in COUNTRY_ALIASES and key not in US_STATE_CODES:
            return COUNTRY_ALIASES[key]
        if key in US_STATE_CODES and key not in COUNTRY_ALIASES:
            return 'US'
    if city:
        return CITY_COUNTRY.get(city)
    return None

def parse_places(location):
    """Return [{'city', 'country'}] in source order. Either value can be null, never both."""
    places = []
    if not location: return places
    for raw_part in re.split(r'[;|]', str(location)):
        part = re.sub(r'^\s*(remote|hybrid|onsite|on-site)\s*[-:]\s*', '', raw_part, flags=re.I).strip()
        part = re.sub(r'\s*\((remote|hybrid|onsite|on-site)\)\s*', '', part, flags=re.I).strip()
        if not part or part.lower() in NON_CITY: continue
        tokens = [t.strip() for t in part.split(',') if t.strip()]
        if not tokens: continue
        city = _canonical_city(tokens[0])
        country = _infer_country(tokens, city)
        if not country and city: country = CITY_COUNTRY.get(city)
        place = {'city': city, 'country': country}
        if (city or country) and place not in places: places.append(place)
    return places

def parse_location(location):
    """Return (cities, country, is_nyc) from a raw location string.

    country is an ISO alpha-2 string when every parsed place shares one country,
    a sorted list of ISO codes when locations span countries, or null when unknown.
    """
    places = parse_places(location)
    cities = list(dict.fromkeys(p['city'] for p in places if p['city']))
    countries = list(dict.fromkeys(p['country'] for p in places if p['country']))
    if len(countries) == 1: country_out = countries[0]
    elif len(countries) > 1: country_out = sorted(countries)
    else: country_out = None
    return cities, country_out, 'New York' in cities

def normalize_public_job(row):
    workplace = normalize_workplace(row.get('workplace'), row.get('remote'))
    cities, country, is_nyc = parse_location(row.get('location'))
    out = dict(row)
    out['workplace'] = workplace
    out['remote'] = workplace == 'remote'
    out['employment_type'] = normalize_employment_type(row.get('employment_type'))
    out['is_nyc'] = is_nyc
    out['cities'] = cities
    out['country'] = country
    out['places'] = parse_places(row.get('location'))
    return out

def job_fingerprint(job):
    return {k: v for k, v in job.items() if k != 'last_seen'}

def dataset_fingerprint(dataset):
    jobs = [job_fingerprint(j) for j in (dataset.get('jobs') or [])]
    return {
        'schema_version': dataset.get('schema_version'),
        'count': dataset.get('count'),
        'categories': dataset.get('categories'),
        'jobs': jobs,
    }

def public_dataset_unchanged(previous, current):
    if not previous: return False
    return dataset_fingerprint(previous) == dataset_fingerprint(current)

def write_public_dataset(path, dataset):
    previous = None
    if os.path.exists(path):
        try: previous = json.load(open(path))
        except (OSError, json.JSONDecodeError): previous = None
    if public_dataset_unchanged(previous, dataset):
        print('public dataset unchanged; leaving', path, 'as-is')
        return False
    os.makedirs(os.path.dirname(path), exist_ok=True)
    json.dump(dataset, open(path, 'w'), indent=1, ensure_ascii=False)
    return True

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
            row = normalize_public_job(row)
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
    dataset = {'schema_version': 1, 'generated_at': now, 'run_date': today, 'count': len(pub),
               'categories': CATEGORIES, 'jobs': pub}
    write_public_dataset(PUBLIC, dataset)
    from collections import Counter
    counts = Counter(c['decision'] for c in dec)
    json.dump({'generated_at': now, 'run_date': today, 'decision_counts': counts,
               'public_count': len(pub), 'items': priv}, open(PRIVATE, 'w'), indent=1, ensure_ascii=False)
    json.dump(state, open(STATE, 'w'), indent=1)
    print('public', len(pub), 'private', len(priv), dict(counts))

if __name__ == '__main__':
    main()
