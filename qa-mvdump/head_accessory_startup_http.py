"""Retain only catalog pack IDs and HTTP outcomes from the owned GL test server."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sqlite3


GIN = re.compile(r'^\[GIN\] \d{4}/\d{2}/\d{2} - \d{2}:\d{2}:\d{2}\s*\|\s*(\d{3})'
                 r'\s*\|[^|\r\n]+\|[^|\r\n]+\|\s*(GET|HEAD|POST)\s+"([^"\r\n]+)"\s*$')
PACK_PATH = re.compile(r'/(static|static_map|static_virtual)/([a-z0-9]{6})')
PACK_ID = re.compile(r'[a-z0-9]{6}')
UPSTREAM_HTTP = re.compile(r'\bstatic_virtual: upstream returned ([45]\d{2}) for ([a-z0-9]{6})\s*$')
PHASES = {'settings', 'download_wait', 'home_wait'}
MAX_RETAINED = 64


def catalog_pack_ids(path):
    with sqlite3.connect(path.resolve(strict=True).as_uri() + '?mode=ro', uri=True) as db:
        rows = db.execute('SELECT pack_name FROM m_asset_pack UNION '
                          'SELECT pack_name FROM m_asset_package_mapping UNION '
                          'SELECT metapack_name FROM m_asset_package_mapping WHERE metapack_name IS NOT NULL')
        return {name for name, in rows if isinstance(name, str) and PACK_ID.fullmatch(name)}


def report(log_lines, known, phase):
    received, failed, upstream = Counter(), Counter(), Counter()
    last_response = {}
    for raw in log_lines:
        # Gin's default formatter writes a quoted request target. Keep only its path
        # for matching. Neither the target, the query nor the peer is emitted below.
        gin = GIN.fullmatch(raw.rstrip())
        if gin:
            status, method, target = gin.groups()
            status = int(status)
            path = target.partition('?')[0]
            pack = PACK_PATH.fullmatch(path)
            if method in ('GET', 'HEAD') and pack and pack[2] in known:
                channel, name = pack.groups()
                received['catalogPack'] += 1
                last_response[channel, name] = status
                if 400 <= status <= 599:
                    failed[channel, name, status] += 1
            elif path == '/login/login':
                received['login'] += 1
                if 400 <= status <= 599:
                    received['loginFailure'] += 1
            elif path == '/asset/getPackUrl':
                received['packLookup'] += 1
                if 400 <= status <= 599:
                    received['packLookupFailure'] += 1
            elif path.startswith('/static/'):
                received['otherStatic'] += 1
                if 400 <= status <= 599:
                    received['otherStaticFailure'] += 1
        else:
            upstream_http = UPSTREAM_HTTP.search(raw)
            if upstream_http and upstream_http[2] in known:
                status, name = upstream_http.groups()
                upstream[name, int(status)] += 1
    network = [{'route': channel, 'pack': name, 'status': status, 'count': count,
                'latestResponseSuccessful': 200 <= last_response[channel, name] < 300}
               for (channel, name, status), count in failed.most_common(MAX_RETAINED)]
    from_upstream = [{'pack': name, 'status': status, 'count': count}
                     for (name, status), count in upstream.most_common(MAX_RETAINED)]
    return {
        'phase': phase if phase in PHASES else 'not-observed',
        'http': dict(received),
        'failedCatalogPackRequests': network,
        'failedUpstreamMetapackResponses': from_upstream,
        'additionalFailureTuplesOmitted': max(0, len(failed)-MAX_RETAINED) + max(0, len(upstream)-MAX_RETAINED),
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--server-log', required=True, type=Path)
    cli.add_argument('--asset-db', required=True, type=Path)
    cli.add_argument('--driver-report', required=True, type=Path)
    cli.add_argument('--output', required=True, type=Path)
    args = cli.parse_args()
    private = json.loads(args.driver_report.read_text()) if args.driver_report.is_file() else {}
    phase = (private.get('native_download_progress') or {}).get('phase')
    known = catalog_pack_ids(args.asset_db)
    if args.server_log.is_file():
        with args.server_log.open(errors='replace') as log:
            results = report(log, known, phase)
    else:
        results = report((), known, phase)
    text = json.dumps(results, indent=2) + '\n'
    args.output.write_text(text)
    print(text, end='')


if __name__ == '__main__':
    main()
