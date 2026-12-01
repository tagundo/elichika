"""Classify owned Go asset completion records without retaining request paths."""
import json
import math
import re


ARTIFACT = 'native-network-diagnostics.json'
MAX_ARTIFACT = 3 * 1024 * 1024
MAX_EVENTS = 30000
ROUTE_CODES = {'static': 0, 'static_map': 2, 'static_virtual': 3}
ROUTES = ('staticFlat', 'staticNested', 'staticMapped', 'staticVirtual')
METHODS = ('get', 'head')
STATUS_CODES = {200: 'ok200', 206: 'partial206', 400: 'bad400', 404: 'missing404', 429: 'limited429',
                500: 'internal500', 502: 'gateway502', 503: 'unavailable503', 504: 'timeout504', 522: 'upstream522'}
STATUS_GROUPS = ('other1xx', 'other2xx', 'other3xx', 'other4xx', 'other5xx')
INPUT_COUNTERS = {'metadata_events': 'metadataEvents', 'tail_dropped_events': 'droppedEvents',
                  'artifact_write_failures': 'artifactWriteFailures', 'gaps': 'collectorGaps',
                  'http_backlog_samples': 'httpBacklogSamples', 'oversized_lines': 'oversizedLines',
                  'class_events': 'ownedExceptionClassMentions'}


def extend_loopback_asset_pattern(pattern):
    path = r'(/static/[A-Za-z0-9_-]{1,160})'
    if pattern.pattern.count(path) != 1 or pattern.groups != 5:
        raise ValueError('pinned loopback asset logger pattern differs')
    tail = r'(/(?:static/[A-Za-z0-9_-]{1,160}(?:/[A-Za-z0-9_.-]{1,160})?|static_map/[A-Za-z0-9_-]{1,160}|static_virtual/[A-Za-z0-9_-]{1,160}))'
    return re.compile(pattern.pattern.replace(path, tail), pattern.flags)


def completion(line, pattern, maximum):
    if not isinstance(line, str) or len(line) > maximum:
        return None
    observed = pattern.fullmatch(line.rstrip('\r\n'))
    if observed is None:
        return None
    _, base, *suffix = observed[5].split('/')
    if any(segment in ('.', '..') for segment in suffix):
        return None
    route = 1 if base == 'static' and len(suffix) == 2 else ROUTE_CODES[base]
    return {'routeCode': route, 'status': int(observed[2]), 'methodCode': int(observed[4] == 'HEAD')}


def _int(value, low, high):
    return type(value) is int and low <= value <= high


def _identity(obj):
    return (isinstance(obj, dict) and set(obj) == {'pid', 'start_ticks'} and _int(obj['pid'], 1, 2**31-1) and
            isinstance(obj['start_ticks'], str) and re.fullmatch(r'[0-9]{1,32}', obj['start_ticks']) is not None)


def _clock(value):
    return type(value) in (int, float) and 0 <= value < 2**53 and math.isfinite(value)


def project(report, artifact):
    """Return only exact fixed count and completeness keys from one closed reader."""
    if not isinstance(report, dict) or not isinstance(artifact, dict) or set(artifact) != (
            {'summary', 'prefix', 'tail', 'raw_logcat_bytes_retained', 'headers_or_payloads_retained'}):
        return None
    summary = artifact['summary']
    if (summary != report.get('early_network_diagnostics') or not isinstance(summary, dict) or
            summary.get('path') != ARTIFACT or summary.get('cause') != 'UNKNOWN' or
            not _identity(summary.get('game_identity')) or not _identity(summary.get('host_identity')) or
            not _int(artifact['raw_logcat_bytes_retained'], 0, 0) or artifact['headers_or_payloads_retained'] is not False):
        return None
    reader = summary.get('reader')
    if not isinstance(reader, dict) or not all(reader.get(name) is True for name in ('started', 'exit_proved', 'writer_stopped')):
        return None
    source_counts = summary.get('counters')
    if not isinstance(source_counts, dict) or not all(_int(source_counts.get(key), 0, 2**31-1) for key in INPUT_COUNTERS):
        return None
    prefix, tail = artifact['prefix'], artifact['tail']
    if (not isinstance(prefix, list) or not isinstance(tail, list) or len(prefix) + len(tail) > MAX_EVENTS or
            len(prefix) + len(tail) + source_counts['tail_dropped_events'] != source_counts['metadata_events']):
        return None
    totals = {route: {method: dict.fromkeys((*STATUS_CODES.values(), *STATUS_GROUPS), 0)
                      for method in METHODS} for route in ROUTES}
    samples = 0
    for group in (prefix, tail):
        for row in group:
            if not isinstance(row, dict) or not _clock(row.get('monotonic')) or not _clock(row.get('wall_epoch')):
                return None
            if row.get('kind') == 'owned-go-tcp' and row.get('reason') == 'download-error':
                if row.get('host_identity') != summary['host_identity']:
                    return None
                samples += 1
            if row.get('kind') != 'server-asset-completion':
                continue
            if set(row) != {'kind', 'monotonic', 'wall_epoch', 'routeCode', 'methodCode', 'status'}:
                return None
            route, method, status = (row[key] for key in ('routeCode', 'methodCode', 'status'))
            if not (_int(route, 0, len(ROUTES) - 1) and _int(method, 0, len(METHODS) - 1) and _int(status, 100, 599)):
                return None
            bucket = STATUS_CODES.get(status, STATUS_GROUPS[status // 100 - 1])
            totals[ROUTES[route]][METHODS[method]][bucket] += 1
    counts = {out: source_counts[key] for key, out in INPUT_COUNTERS.items()}
    return {'available': True, 'collectorClosed': True, 'sameReport': True, 'causeProven': False,
            'downloadErrorSamplesWithTcp': samples, 'counters': counts, 'completedResponses': totals}


def read_counts(report, path):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_ARTIFACT:
            return None
        with path.open('rb') as source:
            raw = source.read(MAX_ARTIFACT + 1)
        if len(raw) <= MAX_ARTIFACT:
            return project(report, json.loads(raw))
    except (OSError, ValueError, RecursionError):
        pass
    return None
