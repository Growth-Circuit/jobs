#!/usr/bin/env python3
"""Checks that open jobs already on the board survive borderline scores and a missing inbox file."""
import json, os, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from classify import keep_listed
from fetch_sources import published_boards

live = {'id': 'a', 'verification': {'status': 'live'}}
assert keep_listed(live, 'review', 'x', {'a'})[0] == 'include', 'open listed job stays on a borderline score'
assert keep_listed(live, 'review', 'x', set())[0] == 'review', 'new borderline job still goes to review'
assert keep_listed(live, 'skip', 'x', {'a'})[0] == 'skip', 'clear skip still comes off'
for status in ('closed', 'unverified'):
    assert keep_listed({'id': 'a', 'verification': {'status': status}}, 'review', 'x', {'a'})[0] == 'review', status

with tempfile.TemporaryDirectory() as tmp:
    path = os.path.join(tmp, 'jobs.json')
    assert published_boards(path) == {}
    json.dump({'jobs': [
        {'company': 'DualEntry', 'apply_url': 'https://jobs.ashbyhq.com/dualentry/e6146a1a-ca77-478f-8376-9fa92611997a'},
        {'company': 'Bamboo AI', 'apply_url': 'https://withbamboo.com/careers/founding-marketing-engineer'},
    ]}, open(path, 'w'))
    assert published_boards(path) == {('ashby', 'dualentry'): 'DualEntry'}
print('keep listed tests ok')
