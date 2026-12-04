#!/usr/bin/env python3
"""Wait on Linux for the exact producer so macOS starts only once its IPA exists."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time

PRODUCER_PATHS = {
    '.github/workflows/ios-unified.yml',
    '.github/workflows/ios-unified-branch.yml',
    '.github/workflows/ios-unified-followup-branch.yml',
}


def require(condition, explanation):
    if not condition:
        raise RuntimeError(explanation)


def api(path, **query):
    command = ['gh', 'api', '--method', 'GET', path]
    for name, value in query.items():
        command.extend(['-f', f'{name}={value}'])
    return json.loads(subprocess.check_output(command, timeout=25))


def read_producer(repo, run_id, source, pinned_workflow):
    run = api(f'repos/{repo}/actions/runs/{run_id}')
    workflow = run['path'].partition('@')[0]
    require(run['id'] == run_id and run['head_sha'] == source and
            run['repository']['full_name'] == repo and run['head_repository']['full_name'] == repo,
            'The producer run does not belong to this repository and exact source commit')
    require(workflow in PRODUCER_PATHS and (not pinned_workflow or workflow == pinned_workflow),
            'The producer workflow does not match the normal unified IPA workflow')
    return run


def matching_artifacts(rows, source, name):
    return [row for row in rows if row['name'] == name and not row['expired'] and
            (row.get('workflow_run') or {}).get('head_sha') == source]


def prepare(repo, source, run_id, pin, wait_seconds):
    require(re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo), 'Invalid producer repository')
    require(re.fullmatch(r'[a-f0-9]{40}', source), 'Supply the complete exact producer commit')
    name = f'elichika-sifas-ios-UNTESTED-{source}'
    pinned_workflow = None
    if pin is not None and pin.is_file():
        frozen = json.loads(pin.read_text())
        require(frozen['source'] == source and isinstance(frozen['run'], int) and not run_id,
                'The queued producer pin must match the direct parent commit')
        run_id = str(frozen['run'])
        pinned_workflow = frozen['workflow']
    if not run_id:
        rows = api(f'repos/{repo}/actions/artifacts', name=name, per_page=25)['artifacts']
        matches = matching_artifacts(rows, source, name)
        require(matches, 'The QA commit parent has no retained full-candidate IPA')
        run_id = str(max(matches, key=lambda row: row['id'])['workflow_run']['id'])
    require(re.fullmatch(r'[1-9][0-9]+', run_id), 'Invalid exact producer run ID')
    run_id = int(run_id)
    deadline = time.monotonic() + wait_seconds
    previous = None
    failures = 0
    while True:
        remaining = deadline - time.monotonic()
        require(remaining > 0, f'Timed out waiting for IPA producer run {run_id}')
        try:
            run = read_producer(repo, run_id, source, pinned_workflow)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
            failures += 1
            if failures == 4:
                raise
            time.sleep(min(remaining, 25))
            continue
        failures = 0
        state = (run['status'], run['conclusion'])
        if state != previous:
            print(f'IPA producer {run_id} is {state[0]} ({state[1] or "pending"})', flush=True)
            previous = state
        if run['status'] == 'completed':
            require(run['conclusion'] == 'success', f'Exact IPA producer {run_id} finished with {run["conclusion"]}')
            break
        time.sleep(min(remaining, 25))
    for _ in range(10):
        rows = api(f'repos/{repo}/actions/runs/{run_id}/artifacts', name=name, per_page=25)['artifacts']
        matches = matching_artifacts(rows, source, name)
        if matches:
            require(len(matches) == 1 and matches[0]['workflow_run']['id'] == run_id,
                    'The IPA artifact identity is ambiguous or belongs to another run')
            require(matches[0]['size_in_bytes'] > 0, 'The exact IPA artifact is empty')
            return {'source': source, 'run': run_id, 'artifact': name}
        time.sleep(5)
    raise RuntimeError(f'Successful producer run {run_id} did not publish the exact normal IPA artifact')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', required=True)
    parser.add_argument('--source', required=True)
    producer = parser.add_mutually_exclusive_group(required=True)
    producer.add_argument('--run')
    producer.add_argument('--pin', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = prepare(args.repo, args.source, args.run, args.pin, wait_seconds=95 * 60)
    with args.output.open('a') as output:
        for key, value in result.items():
            output.write(f'{key}={value}\n')


if __name__ == '__main__':
    main()
