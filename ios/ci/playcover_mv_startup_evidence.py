"""Capture scoped OS evidence when the exact PlayCover game process exits."""
import json
from pathlib import Path
import re
import stat
import time

from simulator_diagnostics import bounded_command

STARTUP_ERRORS = re.compile(r'UIKitMacHelper|NSInternalInconsistencyException|dyld|Library not loaded|'
                            r'Symbol not found|failed to (?:initialize|load|create)|No supported renderers|Metal.*(?:error|fail)', re.I)


def scrub(value):
    return re.sub(r'(?i)https?://\S+|(?:token|cookie|password|authorization)\s*[:=]\s*\S+|[A-Za-z0-9+/=_-]{64,}',
                  '<redacted>', str(value))[:1000]


def fields(values, keys):
    return {key: scrub(values[key]) if isinstance(values[key], str) else values[key]
            for key in keys if type(values.get(key)) in (int, str)}


def crash_summary(raw, expected, pid, bundle):
    text = raw.decode().lstrip()
    header, end = json.JSONDecoder().raw_decode(text)
    report = json.loads(text[end:]) if text[end:].strip() else header
    if not isinstance(report, dict) or report.get('pid') != pid or report.get('procName') != expected.name or \
            Path(report.get('procPath', '/')).resolve() != expected:
        return None
    if report.get('bundleInfo', {}).get('CFBundleIdentifier') not in (None, bundle):
        return None
    termination = report.get('termination', {})
    triggered = [row for row in report.get('threads', []) if row.get('triggered')]
    return {'pid': pid, 'exception': fields(report.get('exception', {}), ('type', 'signal', 'codes')),
            'termination': fields(termination, ('namespace', 'code', 'indicator', 'byProc', 'byPid')),
            'loader_reasons': [scrub(line) for key in ('details', 'reasons') for line in termination.get(key, [])
                               if isinstance(line, str) and STARTUP_ERRORS.search(line)][:12],
            'frames': [fields(frame, ('imageIndex', 'imageOffset', 'symbol', 'symbolLocation'))
                       for thread in triggered[:2] for frame in thread.get('frames', [])[:24]],
            'images': [fields(image, ('name', 'arch', 'uuid')) for image in report.get('usedImages', [])[:160]]}


def capture_startup(expected, pid, bundle, launched_at):
    directory = Path.home() / 'Library/Logs/DiagnosticReports'
    reports = []
    deadline = time.monotonic() + 20
    while not reports and time.monotonic() < deadline:
        for path in sorted(directory.glob(expected.name + '*.ips'), reverse=True)[:20]:
            try:
                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_mtime < launched_at - 2 or info.st_size > 1024 * 1024:
                    continue
                with path.open('rb') as stream:
                    raw = stream.read(1024 * 1024 + 1)
                if len(raw) > 1024 * 1024:
                    continue
                if summary := crash_summary(raw, expected, pid, bundle):
                    reports.append(summary)
                    break
            except (OSError, ValueError, TypeError, AttributeError):
                continue
        if not reports:
            time.sleep(1)
    seconds = min(480, max(5, int(time.time() - launched_at) + 5))
    logs = bounded_command(['/usr/bin/log', 'show', '--style', 'compact', '--last', str(seconds) + 's',
                            '--predicate', 'processID == ' + str(pid)], timeout=20, cap=256 * 1024, tail=True)
    return {'crash_reports': reports, 'log_returncode': logs['returncode'], 'log_truncated': logs['truncated'],
            'startup_errors': [scrub(line) for line in logs['text'].splitlines() if STARTUP_ERRORS.search(line)][-24:]}
