"""Install the profile's edited costumes with the app's own "Install Costume (zip)" tool (its sukusta/suit folder route),
prove the installed packs, and switch each performer to its edited costume in the real Stage (edited node-scaling QA).
The guest first gets its game userdata.db through the app's own Start server / Stop server (prepare_game_userdata).

Every input is pinned in the profile: the lane-02 archive, each Mod ZIP and the costume bundle inside it. The device
installs the exact Mod ZIP bytes (nothing here builds, edits or re-encodes a bundle or a texture). The installed pack is
pulled back, decrypted with the installer's own XOR stream and must equal the pinned costume bundle.
"""

from contextlib import closing
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlencode
from zipfile import ZipFile

from editor_transport_qa import ensure, wait_for
from install_mv_song_pack_qa import json_request, request
from verify_signed_0540_costume_selection import stage_webview


TOOL = 'install_costume'
# The tool's own per-type drop folder: registry.py install_costume "Drop the zip into sukusta/suit (or use the file
# picker), then pick it." (Download/sukusta = SUKUSTA_DIR on Android, PyServers.kt:74-78).
DROP_FOLDER = '/sdcard/Download/sukusta/suit'
SAFE_NAME = re.compile(r'[A-Za-z0-9_.-]{1,120}')
SAFE_PATH = re.compile(r'/[A-Za-z0-9_./-]{1,240}')
WITNESS = re.compile(r'Original MV costumes deck=(\d+) members=(\d+:\d+(?:,\d+:\d+)*)')
MAX_EVENTS_SECONDS = 600
# The app's game server service and the two intents its "Start server" / "Stop server" button sends
# (ServerService.kt ACTION_START via startForegroundService, ACTION_STOP via startService; MainActivity.onToggle).
SERVER_PACKAGE = 'com.tagundo.elichika'
SERVER_SERVICE = f'{SERVER_PACKAGE}/.ServerService'
SERVER_START, SERVER_STOP = f'{SERVER_PACKAGE}.START', f'{SERVER_PACKAGE}.STOP'


def read_archive(path, digest, profile):
    """The lane-02 archive: the profile's Mod ZIPs in order, each holding the pinned costume bundle."""
    spec, costumes = profile['suitsArchive'], profile['costumes']
    data = path.read_bytes()
    ensure(len(data) == spec['bytes'] and sha256(data).hexdigest() == digest == spec['sha256'],
           'The edited-suit archive differs from the profile')
    mods = []
    with ZipFile(io.BytesIO(data)) as archive:
        ensure(archive.namelist() == [c['modZip']['name'] for c in costumes], 'The edited-suit archive has other members')
        for costume in costumes:
            mod = archive.read(costume['modZip']['name'])
            ensure(len(mod) == costume['modZip']['bytes'] and sha256(mod).hexdigest() == costume['modZip']['sha256'],
                   f'Mod ZIP {costume["modZip"]["name"]} differs from the profile')
            with ZipFile(io.BytesIO(mod)) as inner:
                ensure(sorted(inner.namelist()) == sorted(['modinstall.txt', costume['costumeFile']['name'],
                                                           costume['thumbnailFile']['name']]),
                       f'Mod ZIP {costume["modZip"]["name"]} has other members')
                bundle = inner.read(costume['costumeFile']['name'])
            ensure(len(bundle) == costume['costumeFile']['bytes']
                   and sha256(bundle).hexdigest() == costume['costumeFile']['sha256'],
                   f'The costume bundle in {costume["modZip"]["name"]} differs from the profile')
            mods.append({'position': costume['position'], 'name': costume['modZip']['name'], 'data': mod})
    return mods


def _pull(device, remote, local):
    ensure(SAFE_PATH.fullmatch(remote) is not None and '..' not in remote.split('/'), f'Unsafe Android path {remote}')
    with open(local, 'xb') as output:
        subprocess.run([*device.command, 'exec-out', 'cat', remote], stdout=output, stderr=subprocess.PIPE,
                       timeout=120, check=True)
    return Path(local)


def _rows(path, sql, params=()):
    with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        return db.execute(sql, params).fetchall()


def game_suits(device, root):
    """m_suit of the app's GL masterdata, as the Stage and the preview server read it."""
    with TemporaryDirectory(prefix='nodescale-suits-') as folder:
        master = _pull(device, f'{root}/assets/db/gl/masterdata.db', Path(folder) / 'masterdata.db')
        return {row[0]: {'memberId': row[1], 'modelAssetPath': row[2], 'name': row[3]}
                for row in _rows(master, 'SELECT id, member_m_id, model_asset_path, name FROM m_suit')}


def _userdata_tables(device, root):
    """Table names of the game server's userdata.db, or None while the file does not exist."""
    path = f'{root}/userdata.db'
    if device.run('shell', 'ls', path, required=False).strip() != path:
        return None
    with TemporaryDirectory(prefix='nodescale-userdata-') as folder:
        local = _pull(device, path, Path(folder) / 'userdata.db')
        try:
            return sorted(name for (name,) in _rows(local, "SELECT name FROM sqlite_master WHERE type = 'table'"))
        except sqlite3.DatabaseError as error:
            return [f'unreadable: {type(error).__name__}: {error}'[:200]]


def _server_port(device, root):
    """The game server's listen port: server_address in config.json, else the app default (ServerService.kt)."""
    raw = device.run('shell', 'cat', f'{root}/config.json', required=False)
    try:
        address = json.loads(raw).get('server_address') if raw.strip() else None
    except (ValueError, AttributeError):
        address = None
    address = address if isinstance(address, str) and address else '0.0.0.0:8080'
    port = address.rsplit(':', 1)[-1]
    ensure(port.isdigit() and 0 < int(port) < 65536, f'Unexpected game server address {address!r}')
    return int(port)


def _listening(device, port):
    """Whether a TCP socket listens on PORT (state 0A in /proc/net/tcp or tcp6)."""
    suffix = f':{port:04X}'
    rows = [row for table in ('/proc/net/tcp', '/proc/net/tcp6')
            for row in device.run('shell', 'cat', table, required=False).splitlines()]
    return any(len(fields) > 3 and fields[1].endswith(suffix) and fields[3] == '0A' for fields in map(str.split, rows))


def _server_service_alive(device):
    """ServerService still has a ServiceRecord: active, pending, restarting or being destroyed ("  * [Pending |
    Restarting |Destroy ]ServiceRecord{...}" in ActiveServices' dump). An unreadable answer counts as alive."""
    out = device.run('shell', 'dumpsys', 'activity', 'services', SERVER_PACKAGE, timeout=60, required=False)
    records = [line.strip() for line in out.splitlines() if line.strip().startswith('* ') and 'ServiceRecord{' in line]
    return not out.strip() or any(f' {SERVER_SERVICE} ' in record or f' {SERVER_SERVICE}}}' in record for record in records)


def prepare_game_userdata(device, root, user):
    """Give a freshly installed app its game userdata.db the way a player does: Start server once, then Stop server.

    Install Costume (zip) writes every user's u_suit row into userdata.db (costume_addon_installer.py, "SELECT user_id
    FROM u_status"), and the Go server creates that file and its tables only when it first starts
    (userdata/database/init.go, main.go userdata.Init() before Listen). The QA guest never starts the game server, so
    at b93556c0 the install answered "no such table: u_status" after writing the JA and GL m_suit rows (run 48448310035).
    Here the app's own Start server intent runs the server until it listens (its tables are committed by then), the
    app's own Stop server intent stops it, and the service must be gone before the install, so the rest of the run
    keeps the stock route's state (game server off). A guest that already has u_status is left untouched.
    """
    receipt = {'tablesBefore': _userdata_tables(device, root)}
    if receipt['tablesBefore'] and 'u_status' in receipt['tablesBefore']:
        receipt['started'] = False
        return receipt
    port = _server_port(device, root)
    ensure(not _listening(device, port), f'Something already listens on the game server port {port}')
    receipt.update(started=True, port=port, serviceAliveBefore=_server_service_alive(device))
    started = device.run('shell', 'am', 'start-foreground-service', '--user', str(user), '-n', SERVER_SERVICE,
                         '-a', SERVER_START).strip()
    receipt['start'] = started[-300:]
    ensure(started and 'Error' not in started and 'Exception' not in started,
           f'Android refused the app Start server intent: {started[-300:]}')
    wait_for(f'the game server listening on port {port} after the app Start server intent',
             lambda: _listening(device, port), 300, interval=1)
    stopped = device.run('shell', 'am', 'startservice', '--user', str(user), '-n', SERVER_SERVICE,
                         '-a', SERVER_STOP).strip()
    receipt['stop'] = stopped[-300:]
    ensure(stopped and 'Error' not in stopped and 'Exception' not in stopped,
           f'Android refused the app Stop server intent: {stopped[-300:]}')
    # stopServer(stopSelfToo = true) awaits the Go process before the service finishes; its onDestroy hands the
    # databases back to the management WebUI (a separate libelichika.so), so the service record is the signal here.
    wait_for('the game server and its service to stop after the app Stop server intent',
             lambda: not _listening(device, port) and not _server_service_alive(device), 120, interval=1)
    receipt['tablesAfter'] = _userdata_tables(device, root)
    ensure(receipt['tablesAfter'] and 'u_status' in receipt['tablesAfter'],
           f'The game server did not create userdata.db with u_status: {(receipt["tablesAfter"] or [])[:8]}')
    return receipt


def _listed(admin):
    """GET /api/options/install_costume: the list the form's file select shows (app.js loadOptions, withLang)."""
    rows = json_request(admin, f'/api/options/{TOOL}?lang=en')['options']
    ensure(isinstance(rows, list) and all(isinstance(row, dict) for row in rows), 'Malformed Install Costume (zip) file list')
    return {row.get('value'): row.get('label') for row in rows}


def drop_and_pick(device, admin, mods):
    """Install Costume (zip) by its folder route: each exact Mod ZIP is copied into Download/sukusta/suit, the tool's own
    file list must show it, and those listed values are what Run receives (run_install).

    Not the "Add files" picker: at b93556c0 adminui/addon_files.py publishes an upload with renameat2(RENAME_NOREPLACE)
    and, on Android, raises on any failure. Android 11-15 MediaProvider FUSE rejects every rename flag with EINVAL, so on
    this Redroid 14 guest each costume upload answers HTTP 400 "The chosen file could not be saved in the add-on drop
    folder." (run 48434654127 attempt 2). The installer job itself is unchanged.
    """
    names = [mod['name'] for mod in mods]
    ensure(len(set(names)) == len(names) and all(SAFE_NAME.fullmatch(name) and name.endswith('.zip') for name in names),
           'Unsafe or repeated Mod ZIP names')
    before = _listed(admin)
    ensure(not set(before) & set(names), f'A Mod ZIP name is already in the clean device installer list: {sorted(before)[:12]}')
    device.run('shell', 'mkdir', '-p', DROP_FOLDER)
    with TemporaryDirectory(prefix='nodescale-drop-') as folder:
        for mod in mods:
            local, remote = Path(folder) / mod['name'], f'{DROP_FOLDER}/{mod["name"]}'
            local.write_bytes(mod['data'])
            device.run('push', str(local), remote, timeout=90)
            ensure(device.run('shell', 'sha256sum', remote, timeout=35).split() == [sha256(mod['data']).hexdigest(), remote],
                   f'The bytes in {remote} differ from Mod ZIP {mod["name"]}')
    shown = _listed(admin)
    missing = [name for name in names if shown.get(name) != name]
    ensure(not missing, f'The Install Costume (zip) file list does not show {missing} from {DROP_FOLDER} '
                        f'(the app cannot see Download/sukusta; check all-files access)')
    # A multi-select sends selectedOptions in list order (app.js collectParams), so Run gets the names in that order.
    return [value for value in shown if value in names]


def add_files_probe(admin, mod):
    """Reported only, never gating, never installed: one "Add files" upload under a probe name, to record the app's
    answer on this device (expected at b93556c0 on Android 11-15 MediaProvider: HTTP 400, drop-folder save failure)."""
    name = 'qa-addfiles-probe.zip'
    try:
        batch = json_request(admin, f'/api/addon-files/{TOOL}/batch', {'files': [{'name': name, 'size': len(mod['data'])}]})
        query = urlencode({'name': name, 'batch': batch['token'], 'index': 0})
        reply = json_request(admin, f'/api/addon-files/{TOOL}?{query}', data=mod['data'], timeout=90,
                             headers={'Content-Type': 'application/octet-stream', 'Content-Length': str(len(mod['data']))})
        return {'accepted': True, 'file': reply.get('file')}
    except Exception as error:  # noqa: BLE001 - a reported-only probe must never fail the run
        return {'accepted': False, 'failureType': type(error).__name__, 'issue': str(error)[:300]}


def run_install(admin, chosen, params, receipt):
    """POST /api/run/install_costume (the tool's Run button) and follow its status stream to the end."""
    job = json_request(admin, f'/api/run/{TOOL}?lang=en', {'addon': chosen, **params})['job_id']
    ensure(re.fullmatch(r'[a-f0-9]{12}', str(job)) is not None, 'Malformed Android costume job ID')
    receipt.update(job=job, progress=[], logs=[])
    deadline = time.monotonic() + MAX_EVENTS_SECONDS
    with request(admin, f'/api/jobs/{job}/events', timeout=30) as stream:
        ensure(stream.status == 200 and stream.getheader('Content-Type', '').startswith('text/event-stream'),
               'No status stream from the costume installer')
        while time.monotonic() < deadline:
            line = stream.readline(16385)
            ensure(line and len(line) <= 16384, 'The costume install status stream ended early or exceeded its limit')
            if not line.startswith(b'data: '):
                continue
            payload = json.loads(line[6:])
            if payload.get('type') == 'progress':
                receipt['progress'].append([payload['done'], payload['total']])
            elif payload.get('type') == 'log':
                receipt['logs'] = (receipt['logs'] + [str(payload.get('line', ''))[:400]])[-40:]
            elif payload.get('type') == 'done':
                receipt.update(status=payload['status'], summary=str(payload.get('summary', ''))[:600])
                ensure(payload['status'] == 'done', f'The costume install failed: {receipt["summary"][:300]}')
                ensure(receipt['progress'][-1:] == [[len(chosen), len(chosen)]],
                       'The costume install reported no completed progress for every file')
                return receipt
    raise RuntimeError('Timed out waiting for the costume install job')


def _keystream(size, k0=12345, k1=0, k2=0):
    out = bytearray(size)
    for index in range(size):
        out[index] = ((k1 ^ k0 ^ k2) >> 24) & 0xFF
        k0 = (0x343fd * k0 + 0x269ec3) & 0xFFFFFFFF
        k1 = (0x343fd * k1 + 0x269ec3) & 0xFFFFFFFF
        k2 = (0x343fd * k2 + 0x269ec3) & 0xFFFFFFFF
    return bytes(out)


def decrypt(data):
    """costume_addon_installer's pack cipher: XOR with the (12345, 0, 0) LCG stream (key1 = key2 = 0 rows only)."""
    stream = _keystream(len(data))
    return (int.from_bytes(data, 'big') ^ int.from_bytes(stream, 'big')).to_bytes(len(data), 'big')


def _pack_paths(device, root, name):
    raw = device.run('shell', 'cat', f'{root}/config.json', required=False)
    try:
        cache = json.loads(raw).get('cdn_cache_dir') if raw.strip() else None
    except ValueError:
        cache = None
    folders = [root]
    if isinstance(cache, str) and SAFE_PATH.fullmatch(cache.rstrip('/') or '/') and '..' not in cache.split('/'):
        folders.insert(0, cache.rstrip('/'))
    found = device.run('shell', 'find', *folders, '-type', 'f', '-name', name, timeout=120, required=False).split()
    return cache, [path for path in found if path.rsplit('/', 1)[-1] == name and SAFE_PATH.fullmatch(path)]


def installed_costumes(device, root, before, profile):
    """New m_suit per edited member -> member_model -> the pack the server serves, decrypted to the pinned bundle."""
    costumes = profile['costumes']
    with TemporaryDirectory(prefix='nodescale-installed-') as folder:
        folder = Path(folder)
        master = _pull(device, f'{root}/assets/db/gl/masterdata.db', folder / 'masterdata.db')
        assets = _pull(device, f'{root}/assets/db/gl/asset_a_en.db', folder / 'asset_a_en.db')
        words = _pull(device, f'{root}/assets/db/gl/dictionary_en_k.db', folder / 'dictionary_en_k.db')
        after = {row[0]: {'memberId': row[1], 'modelAssetPath': row[2], 'name': row[3]}
                 for row in _rows(master, 'SELECT id, member_m_id, model_asset_path, name FROM m_suit')}
        ensure(all(after.get(suit) == row for suit, row in before.items()), 'The costume install changed an existing suit')
        added = {suit: row for suit, row in after.items() if suit not in before}
        ensure(sorted(row['memberId'] for row in added.values()) == sorted(c['memberId'] for c in costumes),
               f'Expected one new suit per edited member, got {sorted((s, r["memberId"]) for s, r in added.items())}')
        rows = []
        for costume in costumes:
            (suit, row), = [(s, r) for s, r in added.items() if r['memberId'] == costume['memberId']]
            ensure(isinstance(suit, int) and suit > 0, f'Unusable new suit id {suit}')
            models = _rows(assets, 'SELECT pack_name, head, size, key1, key2 FROM member_model WHERE asset_path=?',
                           (row['modelAssetPath'],))
            ensure(len(models) == 1, f'Suit {suit} has {len(models)} member_model rows')
            pack, head, size, key1, key2 = models[0]
            ensure(SAFE_NAME.fullmatch(str(pack)) is not None and int(head) == 0 and int(key1) == 0 and int(key2) == 0
                   and int(size) == costume['costumeFile']['bytes'], f'Suit {suit} has an unexpected member_model row')
            key = str(row['name'] or '')
            names = _rows(words, 'SELECT message FROM m_dictionary WHERE id=?', (key[2:] if key.startswith('k.') else key,))
            cache, paths = _pack_paths(device, root, pack)
            ensure(paths, f'The installed pack {pack} is not on the device (cdn_cache_dir {cache!r})')
            decrypted = set()
            for index, path in enumerate(paths):
                plain = decrypt(_pull(device, path, folder / f'{pack}.{index}').read_bytes())
                decrypted.add(sha256(plain).hexdigest())
            rows.append({'position': costume['position'], 'memberId': costume['memberId'], 'suitId': suit,
                         'stockSuitId': costume['stockSuitId'], 'modelAssetPath': row['modelAssetPath'],
                         'dictionaryName': names[0][0] if names else None, 'packName': pack, 'packPaths': paths,
                         'cdnCacheDir': cache, 'decryptedSha256': sorted(decrypted)[0] if len(decrypted) == 1 else None,
                         'modZipSha256': costume['modZip']['sha256']})
            ensure(decrypted == {costume['costumeFile']['sha256']},
                   f'The installed pack {pack} is not the edited costume bundle')
            ensure(rows[-1]['dictionaryName'] == costume['displayName'],
                   f'Suit {suit} is named {rows[-1]["dictionaryName"]!r}, not {costume["displayName"]!r}')
    return rows


def stage_costume(device, pid, *, position=None, suit=None, reveal=False, restore=None):
    """Read, and optionally use, the Stage performer picker (#mv-performer) and its Game costume select.

    Generalised from verify_signed_0540_costume_selection.webview_costume (one performer, 5-10 digit ids): the
    performer is chosen with its own select first, and ids of any length are parsed from the option label.
    """
    expression = r"""
      (() => {
        if (!['127.0.0.1', 'localhost'].includes(location.hostname) || location.hash !== '#mv') return null;
        const data = window.MVStudio?.getState?.();
        const section = document.getElementById('mv-performers');
        const inspector = document.getElementById('mv-inspector');
        const toggle = document.getElementById('mv-inspector-toggle');
        const assets = document.getElementById('mv-assets');
        const panel = {inspectorHidden: inspector ? inspector.hidden === true : null,
                       performersOpen: section ? section.open === true : null,
                       assetsOpen: assets ? assets.open === true : null};
        const restore = QA_RESTORE;
        if (QA_REVEAL && section) {
          if (inspector?.hidden && toggle && !toggle.hidden) toggle.click();
          if (assets?.open) assets.querySelector('summary')?.click();
          if (!section.open) section.querySelector('summary')?.click();
        } else if (restore && section) {
          if (restore.performersOpen === false && section.open) section.querySelector('summary')?.click();
          if (restore.assetsOpen === true && assets && !assets.open) assets.querySelector('summary')?.click();
          if (restore.inspectorHidden === true && inspector && !inspector.hidden && toggle && !toggle.hidden) toggle.click();
        }
        const actors = data?.project?.performers || [];
        const wanted = actors.find(actor => actor.position === QA_POSITION);
        let performer = document.getElementById('mv-performer');
        let switched = false;
        if (QA_POSITION && wanted && performer && !performer.disabled && performer.value !== String(wanted.id)) {
          performer.value = String(wanted.id);
          performer.dispatchEvent(new Event('change', {bubbles:true}));
          performer = document.getElementById('mv-performer');
          switched = true;
        }
        const field = document.getElementById('mv-performer-costume');
        if (QA_REVEAL && field) field.scrollIntoView({block:'center', inline:'nearest'});
        const options = [...(field?.options || [])];
        const parse = label => {
          const text = String(label || '');
          const match = text.match(/\(([0-9]{1,10})(?:\s*·\s*([^)]*))?\)\s*$/);
          return match ? {id:Number(match[1]), variant:!!match[2]?.match(/[0-9]/), name:text.slice(0, match.index).trim()} : null;
        };
        const target = options.find(option => {
          const read = parse(option.label);
          return read?.id === QA_WANT && !read.variant && !option.disabled;
        });
        const current = actors.find(actor => String(actor.id) === performer?.value);
        const report = {
          panel, switched,
          performer: performer ? {value:performer.value, disabled:performer.disabled, options:performer.options.length,
                                  position:current?.position ?? null} : null,
          field: field ? {selected:parse(options[field.selectedIndex]?.label)?.id ?? null,
                          selectedLabel:options[field.selectedIndex]?.label ?? null, disabled:field.disabled,
                          visible:field.getClientRects().length > 0, options:options.length,
                          available:options.map(option => parse(option.label)?.id ?? null),
                          targetFound:!!target, targetLabel:target?.label ?? null} : null,
          source:data?.project?.source ? {kind:data.project.source.kind, liveId:data.project.source.liveId,
            assetId:data.project.source.assetId, pickerStageId:data.project.source.pickerStageId,
            deckType:data.project.source.deck?.deckType} : null,
          actors:actors.map(actor => ({id:String(actor.id), position:actor.position, memberId:actor.memberId,
                                       suit:actor.costumeId, suitSource:actor.suitSource})),
          imported:document.getElementById('mv-open')?.disabled === false,
          changed:false, refused:false,
        };
        if (QA_WANT && target && current?.position === QA_POSITION && !field.disabled && field.getClientRects().length
            && field.value !== target.value) {
          field.value = target.value;
          field.dispatchEvent(new Event('change', {bubbles:true}));
          report.changed = true;
          report.refused = field.value !== target.value;
        }
        return report;
      })()
    """
    for name, value in (('QA_POSITION', position), ('QA_WANT', suit), ('QA_REVEAL', reveal), ('QA_RESTORE', restore)):
        expression = expression.replace(name, json.dumps(value))
    return stage_webview(device, pid, expression)


def witness(device, worker):
    """The worker's own cast line (mv_bootstrap.cpp): deck and memberId:suitId of every loaded member."""
    rows = WITNESS.findall(device.native_mv_log(worker))
    if not rows:
        return None
    deck, members = rows[-1]
    return {'deck': int(deck), 'members': sorted([int(a), int(b)] for a, b in (pair.split(':') for pair in members.split(',')))}
