#!/usr/bin/env python3
"""Checks for public-dataset normalization, location tags, and no-op writes."""
import json, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from build_dataset import (
    parse_places,
    normalize_employment_type, normalize_public_job, normalize_workplace,
    parse_location, public_dataset_unchanged, write_public_dataset,
)

failures = []

def check(cond, msg):
    if not cond: failures.append(msg)

check(normalize_workplace('on-site') == 'onsite', 'on-site -> onsite')
check(normalize_workplace('ON_SITE') == 'onsite', 'ON_SITE -> onsite')
check(normalize_workplace('hybrid') == 'hybrid', 'hybrid stays hybrid')
check(normalize_workplace(None, True) == 'remote', 'missing workplace + remote flag -> remote')
check(normalize_employment_type('fulltime') == 'full_time', 'fulltime -> full_time')
check(normalize_employment_type('Full-Time') == 'full_time', 'Full-Time -> full_time')
check(normalize_employment_type('intern') == 'internship', 'intern -> internship')

hybrid = normalize_public_job({
    'location': 'London', 'remote': True, 'workplace': 'hybrid', 'employment_type': 'fulltime',
})
check(hybrid['workplace'] == 'hybrid' and hybrid['remote'] is False, 'hybrid role is not remote')
check(hybrid['employment_type'] == 'full_time', 'hybrid role employment_type normalized')
check(hybrid['cities'] == ['London'] and hybrid['country'] == 'GB' and hybrid['is_nyc'] is False, 'London tags')

nyc_cases = [
    'New York, New York',
    'New York, NY, US',
    'New York City',
    'New York, NY, US; San Francisco, US',
]
for loc in nyc_cases:
    cities, country, is_nyc = parse_location(loc)
    check(is_nyc is True and 'New York' in cities, f'NYC parse failed for {loc!r}: {cities}')

cities, country, is_nyc = parse_location('New York, NY, US; San Francisco, US; London, GB')
check(cities == ['New York', 'San Francisco', 'London'], f'multi-city order: {cities}')
check(country == ['GB', 'US'], f'multi-country: {country}')
check(is_nyc is True, 'multi-city NYC')

cities, country, is_nyc = parse_location('San Mateo, California; Remote - United States; Remote - Canada')
check(cities == ['San Mateo'] and country == ['CA', 'US'] and is_nyc is False, f'San Mateo/US/CA: {cities} {country}')

check(parse_places('New York, NY, US; San Francisco, US; London, GB') == [
    {'city': 'New York', 'country': 'US'}, {'city': 'San Francisco', 'country': 'US'}, {'city': 'London', 'country': 'GB'},
], 'each city keeps its own country')
check(parse_places('San Mateo, California; Remote - United States; Remote - Canada') == [
    {'city': 'San Mateo', 'country': 'US'}, {'city': None, 'country': 'US'}, {'city': None, 'country': 'CA'},
], 'remote countries have no city')
check(parse_places('Stockholm; London') == [{'city': 'Stockholm', 'country': 'SE'}, {'city': 'London', 'country': 'GB'}], 'bare cities')
check(parse_places('Remote') == [], 'bare Remote has no places')

cities, country, is_nyc = parse_location('Remote')
check(cities == [] and country is None and is_nyc is False, 'bare Remote has no city/country')

cities, country, is_nyc = parse_location('Mumbai, MH, IN')
check(cities == ['Mumbai'] and country == 'IN', f'Mumbai: {cities} {country}')

prev = {
    'schema_version': 1, 'generated_at': '2026-12-22T10:00:00Z', 'run_date': '2026-12-22',
    'count': 1, 'categories': ['marketing_engineering'],
    'jobs': [{'id': 'gcj_1', 'title': 'Marketing Engineer', 'last_seen': '2026-12-22', 'first_seen': '2026-12-22'}],
}
same = json.loads(json.dumps(prev))
same['generated_at'] = '2026-12-23T10:00:00Z'
same['run_date'] = '2026-12-23'
same['jobs'][0]['last_seen'] = '2026-12-23'
check(public_dataset_unchanged(prev, same), 'timestamp-only changes should count as unchanged')
changed = json.loads(json.dumps(same))
changed['jobs'][0]['title'] = 'Growth Engineer'
check(not public_dataset_unchanged(prev, changed), 'title change should count as changed')

with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, 'jobs.json')
    json.dump(prev, open(path, 'w'))
    wrote = write_public_dataset(path, same)
    kept = json.load(open(path))
    check(wrote is False, 'no-op write should return False')
    check(kept['generated_at'] == prev['generated_at'], 'no-op write must keep generated_at')
    check(kept['jobs'][0]['last_seen'] == '2026-12-22', 'no-op write must keep last_seen')

if failures:
    print('BUILD DATASET TESTS FAILED')
    for f in failures: print(' -', f)
    sys.exit(1)
print('build dataset tests ok')
