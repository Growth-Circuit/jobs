#!/usr/bin/env python3
"""Quick privacy checks: a title containing Email passes; an email address still fails."""
import json, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, 'privacy_check.py')

def sample_job(**overrides):
    job = {
        'id': 'gcj_testemail0001',
        'title': 'Email Marketing Engineer',
        'company': 'Example Co',
        'location': 'New York, NY, US',
        'remote': False,
        'workplace': 'hybrid',
        'apply_url': 'https://jobs.ashbyhq.com/example/email-marketing-engineer',
        'source': 'ats:ashby',
        'source_url': None,
        'posted_at': '2026-12-22',
        'first_seen': '2026-12-22',
        'last_seen': '2026-12-22',
        'category': 'marketing_engineering',
        'salary': None,
        'employment_type': 'full_time',
        'curated': False,
        'status': 'live',
        'is_nyc': True,
        'cities': ['New York'],
        'country': 'US',
    }
    job.update(overrides)
    return job

def write_dataset(path, jobs):
    json.dump({
        'schema_version': 1,
        'generated_at': '2026-12-22T00:00:00Z',
        'run_date': '2026-12-22',
        'count': len(jobs),
        'categories': ['marketing_engineering'],
        'jobs': jobs,
    }, open(path, 'w'), indent=1)

def run_check(path):
    return subprocess.run([sys.executable, CHECK, path], capture_output=True, text=True)

def main():
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        ok_path = os.path.join(tmp, 'email-title.json')
        write_dataset(ok_path, [sample_job()])
        ok = run_check(ok_path)
        if ok.returncode != 0:
            failures.append('title containing Email should pass:\n' + ok.stdout + ok.stderr)

        bad_path = os.path.join(tmp, 'email-address.json')
        write_dataset(bad_path, [sample_job(title='Email Marketing Engineer', company='Contact jobs@example.com')])
        bad = run_check(bad_path)
        if bad.returncode == 0 or 'email address' not in (bad.stdout + bad.stderr):
            failures.append('email address should fail:\n' + bad.stdout + bad.stderr)

        live = run_check(os.path.join(HERE, 'data', 'jobs.json'))
        if live.returncode != 0:
            failures.append('current data/jobs.json should pass:\n' + live.stdout + live.stderr)

    if failures:
        print('PRIVACY TESTS FAILED')
        for f in failures: print(' -', f)
        sys.exit(1)
    print('privacy tests ok: Email title passes, email address fails, data/jobs.json passes')

if __name__ == '__main__':
    main()
