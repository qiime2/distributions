#!/usr/bin/env python

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from alp.common import ActionAdapter


API = 'https://api.github.com'

# a push or PR should start the run within seconds; this covers a slow queue
START_TIMEOUT = 15 * 60
# matches lib-build-docs' 75m job timeout, plus env setup and queueing
RUN_TIMEOUT = 120 * 60
POLL_INTERVAL = 30


def call(path):
    request = urllib.request.Request(
        API + path,
        headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN'],
                 'Accept': 'application/vnd.github+json',
                 'X-GitHub-Api-Version': '2022-11-28'})

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        print(f'GET {path} -> HTTP {e.code}: {e.read()[:500]!r}')
        raise


def latest_run(repo, workflow, commit, event):
    """The newest run of workflow for commit and event, or None.

    Newest wins, so a manual re-run of a failed build is picked up.
    """
    query = urllib.parse.urlencode(
        {'head_sha': commit, 'event': event, 'per_page': 1})
    runs = call(f'/repos/{repo}/actions/workflows/{workflow}/runs?{query}')

    return (runs.get('workflow_runs') or [None])[0]


def main(repo, commit, event, workflow):
    print(f'Waiting for {workflow} ({event}) in {repo} at {commit}')
    started = time.time()
    run = None

    while True:
        run = latest_run(repo, workflow, commit, event)
        elapsed = time.time() - started

        if run is None:
            print('  no run yet')
            if elapsed > START_TIMEOUT:
                sys.exit(
                    f'::error::no {workflow} run for {commit} ({event}) in'
                    f' {repo} after {START_TIMEOUT // 60}m. Check that the'
                    f' repo has a build-docs caller on this branch.')
        else:
            status, conclusion = run['status'], run['conclusion']
            print(f'  {run["html_url"]}: {status} {conclusion or ""}')

            if status == 'completed':
                break

            if elapsed > RUN_TIMEOUT:
                sys.exit(
                    f'::error::{run["html_url"]} did not finish within'
                    f' {RUN_TIMEOUT // 60}m.')

        time.sleep(POLL_INTERVAL)

    if run['conclusion'] != 'success':
        sys.exit(f'::error::{run["html_url"]} concluded'
                 f' {run["conclusion"]}; docs were not uploaded.')

    print(f'Docs built and uploaded: {run["html_url"]}')

    return {'run_url': run['html_url']}


if __name__ == '__main__':
    ActionAdapter(main)
