"""Saved-costume upgrade check for the edited upgrade profiles (0540-edited, 0550-edited).

The predecessor pack (R28 / R5) maps its one performer slot to a slot costume clone that the profile's pack (R29 / R6)
retires: the new mapping gives the member's own stock suit back. A player who saved the clone must see the stock suit
after the upgrade. This module writes such a player into the game server's userdata.db while the server is stopped
(after the predecessor install), reads it back after the profile's pack has been installed over the predecessor, and
compares the two exactly.

seed(device, root, profile, pins)  one synthetic player (u_status) who owns the retired clone, the stock suit, the
                                   member's first suit and a control member's first suit (u_suit), wears the clone at
                                   HOME (u_member), and saved it in the MV deck and custom MV deck of this song and of
                                   another song, in a live deck (by the member's card) and in a last-play deck. Values
                                   are stored the way Elichika's Go runtime and imported databases do: integers in
                                   u_member/u_suit, JSON text in u_live_mv_deck and u_live_deck, JSON bytes in
                                   u_live_mv_deck_custom, a JSON [card, suit, ...] list in card_with_suit_dict (text for
                                   this song's difficulty, bytes for the other). A control member keeps its own suit
                                   in every one of those slots.
read(device, root, profile, pins)  the same player's rows, every saved use of the retired clone by any player, the
                                   GL masterdata m_suit rows of the retired, stock and saved suits.
check(upgrade, profile)            pure: the seeded rows read back exactly as planned; after the upgrade every row is
                                   the plan with the clone replaced by the stock suit (same storage type), the clone's
                                   ownership row removed and nothing else changed; no player saves the clone; the
                                   masterdata has no clone and keeps the stock suit for the member; no saved suit dangles.

The game server must be stopped while userdata.db is written (mv_song_catalog_delta.py _attach_mv_decks needs a
rollback journal and the stopped-server lock); the file is rewritten in place (same inode, owner and mode) only when its
hash still equals the copy that was edited, and its new hash is read back.
"""

from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

SEED_USER = 540550
SAVED_TABLES = ('u_status', 'u_suit', 'u_member', 'u_live_mv_deck', 'u_live_mv_deck_custom', 'u_live_deck',
                'u_last_play_live_difficulty_deck')
MV_DECKS = ('u_live_mv_deck', 'u_live_mv_deck_custom')
KEYS = {'u_status': ('user_id',), 'u_suit': ('suit_master_id',), 'u_member': ('member_master_id',),
        'u_live_mv_deck': ('live_master_id',), 'u_live_mv_deck_custom': ('live_master_id',),
        'u_live_deck': ('user_live_deck_id',), 'u_last_play_live_difficulty_deck': ('live_difficulty_id',)}
ROLLBACK_JOURNALS = {'delete', 'truncate', 'persist'}
SIDE_FILES = ('-journal', '-wal', '-shm')
STAGING = '/data/local/tmp/nodescale-upgrade-userdata.db'


def _fail(message):
    raise RuntimeError(message)


def _ensure(condition, message):
    if not condition:
        _fail(message)


def encode(value):
    """A stored SQLite value as JSON: [typeof, value] with bytes as ASCII text."""
    if value is None:
        return ['null', None]
    if isinstance(value, bytes):
        return ['blob', value.decode('ascii', 'replace')]
    if isinstance(value, bool) or isinstance(value, int):
        return ['integer', int(value)]
    if isinstance(value, float):
        return ['real', value]
    return ['text', value]


def _number(cell):
    kind, value = cell
    if kind == 'integer':
        return value
    if kind in ('text', 'blob') and isinstance(value, str) and value.strip().lstrip('-').isdigit():
        return int(value)
    return None


def plan(profile, pins, masterdata):
    """The synthetic player's rows: {table: [{column: python value}]} (values typed as they will be stored)."""
    spec = profile['predecessorPackage']
    member, retired, stock, first = profile['members'][0], spec['retiredSuit'], spec['stockSuit'], spec['firstSuit']
    control, other_live, other_difficulty = spec['controlMember'], spec['otherLiveId'], spec['otherDifficultyId']
    _ensure(len(profile['members']) == 1 and member != control, 'The upgrade profile needs one member and a control')
    suits, cards, firsts = masterdata['suits'], masterdata['cards'], masterdata['firstSuits']
    _ensure(suits.get(retired) == member, f'The predecessor install did not register the slot costume {retired}')
    _ensure(suits.get(stock) == member, f'The masterdata lacks the stock suit {stock} for member {member}')
    _ensure(firsts.get(member) == first, f'Member {member} first suit {firsts.get(member)} differs from the profile')
    _ensure(cards.get(member) and cards.get(control) and firsts.get(control), 'The masterdata lacks the test cards')
    card, control_card, control_suit = cards[member], cards[control], firsts[control]
    live, difficulty = pins['liveId'], pins['nativeDifficultyId']

    def text(value):
        return str(value)

    def blob(value):
        return str(value).encode('ascii')

    def deck(live_id, slot, cast):
        row = {'user_id': SEED_USER, 'live_master_id': live_id}
        row[f'member_master_id_{slot}'], row[f'suit_master_id_{slot}'] = cast(member), cast(retired)
        row[f'member_master_id_{slot + 1}'], row[f'suit_master_id_{slot + 1}'] = cast(control), cast(control_suit)
        return row

    pairs = json.dumps([card, retired, control_card, control_suit], separators=(',', ':'))
    return {
        'u_status': [{'user_id': SEED_USER}],
        'u_suit': [{'user_id': SEED_USER, 'suit_master_id': suit, 'is_new': 0}
                   for suit in sorted({retired, stock, first, control_suit})],
        'u_member': [{'user_id': SEED_USER, 'member_master_id': owner, 'suit_master_id': suit,
                      'custom_background_master_id': 0, 'love_point': 0, 'love_point_limit': 0, 'love_level': 1,
                      'view_status': 1, 'is_new': 0}
                     for owner, suit in sorted({(member, retired), (control, control_suit)})],
        'u_live_mv_deck': [deck(live, 1, text), deck(other_live, 3, text)],
        'u_live_mv_deck_custom': [deck(live, 1, blob), deck(other_live, 3, blob)],
        'u_live_deck': [{'user_id': SEED_USER, 'user_live_deck_id': 1,
                         'card_master_id_1': text(card), 'suit_master_id_1': text(retired),
                         'card_master_id_2': text(control_card), 'suit_master_id_2': text(control_suit)}],
        'u_last_play_live_difficulty_deck': [
            {'user_id': SEED_USER, 'live_difficulty_id': difficulty, 'voltage': 0, 'is_cleared': 0, 'recorded_at': 0,
             'card_with_suit_dict': pairs, 'squad_dict': '[]'},
            {'user_id': SEED_USER, 'live_difficulty_id': other_difficulty, 'voltage': 0, 'is_cleared': 0,
             'recorded_at': 0, 'card_with_suit_dict': pairs.encode('utf-8'), 'squad_dict': '[]'}],
    }


def _columns(db, table):
    return {row[1]: {'type': row[2], 'notnull': bool(row[3]), 'default': row[4]}
            for row in db.execute(f'PRAGMA main.table_info("{table}")')}


def write_plan(path, rows):
    """Insert the planned rows into a local copy of userdata.db; every planned column must exist."""
    with closing(sqlite3.connect(Path(path).as_uri() + '?mode=rw', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        mode, = db.execute('PRAGMA journal_mode').fetchone()
        _ensure(mode in ROLLBACK_JOURNALS, f'userdata.db uses journal mode {mode}')
        triggers = db.execute("SELECT name FROM sqlite_schema WHERE type='trigger'").fetchall()
        _ensure(not triggers, f'userdata.db has triggers {triggers}')
        with db:
            for table, entries in rows.items():
                columns = _columns(db, table)
                _ensure(columns and 'user_id' in columns, f'userdata.db has no player table {table}')
                _ensure(db.execute(f'SELECT 1 FROM "{table}" WHERE user_id=?', (SEED_USER,)).fetchone() is None,
                        f'The synthetic player already has rows in {table}')
                for entry in entries:
                    _ensure(set(entry) <= set(columns), f'{table} lacks columns {sorted(set(entry) - set(columns))}')
                    names = list(entry)
                    db.execute(f'INSERT INTO "{table}" ({",".join(f"{chr(34)}{n}{chr(34)}" for n in names)}) '
                               f'VALUES ({",".join("?" * len(names))})', [entry[n] for n in names])
        return mode


def read_rows(path, retired):
    """The synthetic player's rows (every column, encoded) and every player's saved use of RETIRED."""
    with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        tables = {name for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        rows, uses = {}, []
        for table in SAVED_TABLES:
            if table not in tables:
                rows[table] = None
                continue
            names = list(_columns(db, table))
            order = ','.join(f'"{key}"' for key in KEYS[table])
            rows[table] = [{name: encode(value) for name, value in zip(names, row)} for row in
                           db.execute(f'SELECT * FROM "{table}" WHERE user_id=? ORDER BY {order}', (SEED_USER,))]
            if table == 'u_status':
                continue
            for name in names:
                if not (name.startswith('suit_master_id') or name == 'card_with_suit_dict'):
                    continue
                if name == 'card_with_suit_dict':
                    found = db.execute(f'SELECT user_id, "{name}" FROM "{table}" WHERE typeof("{name}") IN '
                                       f"('text','blob') AND instr(CAST(\"{name}\" AS TEXT), ?) > 0", (str(retired),))
                    for user, raw in found:
                        try:
                            pairs = json.loads(raw.decode('utf-8') if isinstance(raw, bytes) else raw)
                        except ValueError:
                            pairs = []
                        if isinstance(pairs, list) and retired in pairs[1::2]:
                            uses.append([table, name, user])
                    continue
                found = db.execute(f'SELECT user_id, "{name}" FROM "{table}" WHERE "{name}" IN (?,?,?)',
                                   (retired, str(retired), str(retired).encode('ascii')))
                uses += [[table, name, user] for user, _ in found]
        return rows, uses


def read_masterdata(path, ids):
    """m_suit member of each id in IDS, every member's smallest card id and first suit (m_member_init)."""
    with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        marks = ','.join('?' * len(ids))
        suits = dict(db.execute(f'SELECT id, member_m_id FROM m_suit WHERE id IN ({marks})', sorted(ids)))
        cards = dict(db.execute('SELECT member_m_id, MIN(id) FROM m_card GROUP BY member_m_id'))
        firsts = dict(db.execute('SELECT member_m_id, suit_m_id FROM m_member_init'))
        return {'suits': suits, 'cards': cards, 'firstSuits': firsts}


def _saved_suits(rows):
    found = set()
    for table, entries in (rows or {}).items():
        for entry in entries or ():
            for name, cell in entry.items():
                if name.startswith('suit_master_id'):
                    number = _number(cell)
                    if number is not None:
                        found.add(number)
                elif name == 'card_with_suit_dict' and cell[0] in ('text', 'blob'):
                    try:
                        found.update(v for v in json.loads(cell[1])[1::2] if type(v) is int)
                    except (ValueError, TypeError):
                        pass
    return found


def expected_after(rows, retired, stock):
    """The planned rows (encoded) with the retired suit replaced by the stock suit and its ownership row removed."""
    out = deepcopy(rows)
    out['u_suit'] = [row for row in out['u_suit'] if _number(row['suit_master_id']) != retired]
    for table, entries in out.items():
        for entry in entries:
            for name, cell in entry.items():
                if name.startswith('suit_master_id') and _number(cell) == retired:
                    entry[name] = [cell[0], stock if cell[0] == 'integer' else str(stock)]
                elif name == 'card_with_suit_dict' and cell[0] in ('text', 'blob'):
                    pairs = json.loads(cell[1])
                    pairs[1::2] = [stock if value == retired else value for value in pairs[1::2]]
                    entry[name] = [cell[0], json.dumps(pairs, separators=(',', ':'))]
    return out


def encode_plan(rows, path):
    """The plan as read_rows would read it back from PATH's schema (unplanned columns NULL)."""
    with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        out = {}
        for table, entries in rows.items():
            names = list(_columns(db, table))
            out[table] = sorted(({name: encode(entry.get(name)) for name in names} for entry in entries),
                                key=lambda row: [row[key][1] for key in KEYS[table]])
        return out


def check(upgrade, profile):
    """Pure check of report['upgrade'] against the profile."""
    issues = []
    spec = profile['predecessorPackage']
    retired, stock, member = spec['retiredSuit'], spec['stockSuit'], profile['members'][0]
    seeded, after = upgrade.get('seeded') or {}, upgrade.get('after') or {}
    planned = seeded.get('planned')
    if not planned or not after.get('rows'):
        return {'pass': False, 'issues': ['U0: the seeded plan or the after-upgrade rows are missing']}
    if seeded.get('rows') != planned:
        issues.append('U1: the seeded player does not read back exactly as planned')
    uses = seeded.get('retiredUses') or []
    if not uses or any(user != SEED_USER for *_, user in uses):
        issues.append(f'U1: before the upgrade only the synthetic player should save the retired costume: {uses[:6]}')
    if (seeded.get('masterdata') or {}).get('retiredMember') != member:
        issues.append('U1: the predecessor masterdata did not have the retired slot costume before the upgrade')
    want = expected_after(planned, retired, stock)
    for table in SAVED_TABLES:
        if (after['rows'].get(table) or []) != (want.get(table) or []):
            issues.append(f'U2 {table}: after the upgrade {after["rows"].get(table)} != expected {want.get(table)}')
    if after.get('retiredUses'):
        issues.append(f'U3: saved uses of the retired costume remain {after["retiredUses"][:6]}')
    master = after.get('masterdata') or {}
    if master.get('retiredMember') is not None:
        issues.append(f'U4: the masterdata still has the retired costume {retired}')
    if master.get('stockMember') != member:
        issues.append(f'U4: the masterdata stock suit {stock} is not for member {member}')
    if master.get('danglingSuits'):
        issues.append(f'U5: saved suits missing from m_suit {master["danglingSuits"]}')
    if seeded.get('deviceSha256After') == after.get('deviceSha256'):
        issues.append('U2: the upgrade did not change userdata.db')
    if seeded.get('fileMode') != after.get('fileMode'):
        issues.append(f'U6: userdata.db owner/mode changed {seeded.get("fileMode")} -> {after.get("fileMode")}')
    return {'pass': not issues, 'issues': issues, 'retired': retired, 'stock': stock}


# Device side ---------------------------------------------------------------------------------------------------------

def _device_sha(device, path):
    out = device.run('shell', 'sha256sum', path, timeout=60).split()
    _ensure(len(out) == 2 and out[1] == path and len(out[0]) == 64, f'Could not hash {path}: {out[:2]}')
    return out[0]


def _file_mode(device, path):
    """Owner, group, mode and link count (what the game server needs); the inode is reported separately. One token:
    adb shell joins its arguments with spaces for the device shell, so a format with spaces would split."""
    return device.run('shell', 'stat', '-c', '%u:%g:%a:%h', path, timeout=30).strip()


def _inode(device, path):
    return device.run('shell', 'stat', '-c', '%i', path, timeout=30).strip()


def _side_files(device, path):
    return [suffix for suffix in SIDE_FILES
            if device.run('shell', 'ls', path + suffix, required=False).strip() == path + suffix]


def _stopped(device, root):
    import nodescale_costumes as costumes
    from editor_transport_qa import wait_for
    port = costumes._server_port(device, root)
    wait_for('the game server to be stopped before userdata.db is read or written',
             lambda: not costumes._listening(device, port) and not costumes._server_service_alive(device), 120,
             interval=1)
    return port


def _pull_both(device, root, folder):
    import nodescale_costumes as costumes
    userdata = costumes._pull(device, f'{root}/userdata.db', Path(folder) / 'userdata.db')
    master = costumes._pull(device, f'{root}/assets/db/gl/masterdata.db', Path(folder) / 'masterdata.db')
    return userdata, master


def _master_receipt(master_path, profile, rows):
    spec = profile['predecessorPackage']
    saved = _saved_suits(rows)
    master = read_masterdata(master_path, {spec['retiredSuit'], spec['stockSuit'], *saved})
    return {'retiredMember': master['suits'].get(spec['retiredSuit']),
            'stockMember': master['suits'].get(spec['stockSuit']),
            'savedSuits': sorted(saved), 'danglingSuits': sorted(saved - set(master['suits']))}


def seed(device, root, profile, pins):
    """Write the synthetic player into the stopped game server's userdata.db; return the receipt."""
    path = f'{root}/userdata.db'
    receipt = {'user': SEED_USER, 'port': _stopped(device, root), 'fileMode': _file_mode(device, path),
               'inode': _inode(device, path)}
    _ensure(not _side_files(device, path), f'userdata.db has side files {_side_files(device, path)}')
    receipt['deviceSha256Before'] = _device_sha(device, path)
    with TemporaryDirectory(prefix='nodescale-upgrade-') as folder:
        userdata, master_path = _pull_both(device, root, folder)
        _ensure(sha256(userdata.read_bytes()).hexdigest() == receipt['deviceSha256Before'],
                'userdata.db changed while it was copied')
        spec = profile['predecessorPackage']
        master = read_masterdata(master_path, {spec['retiredSuit'], spec['stockSuit'], spec['firstSuit']})
        rows = plan(profile, pins, master)
        receipt['journalMode'] = write_plan(userdata, rows)
        receipt['planned'] = encode_plan(rows, userdata)
        edited = userdata.read_bytes()
        receipt['localSha256'] = sha256(edited).hexdigest()
        import nodescale_costumes as costumes
        _ensure(costumes.SAFE_PATH.fullmatch(path) is not None, f'Unsafe Android path {path}')
        # adb exec-in returns once the host has sent stdin, not when the device has written it (runs 48469287827 and
        # 48469320075 read a different hash right after it). So: push to a staging file (adb sync, then hash it), and
        # copy it over userdata.db in place with a shell command whose exit adb waits for; the inode stays the same.
        device.run('push', str(userdata), STAGING, timeout=120)
        try:
            staged = _device_sha(device, STAGING)
            _ensure(staged == receipt['localSha256'], f'The staged userdata.db differs: {staged} != {receipt["localSha256"]}')
            # Write back only if nothing touched the file meanwhile, with the server still stopped and no journal.
            _stopped(device, root)
            _ensure(not _side_files(device, path) and _device_sha(device, path) == receipt['deviceSha256Before'],
                    'userdata.db changed on the device while the synthetic player was staged')
            device.run('shell', 'cat', STAGING, '>', path, timeout=120)
        finally:
            device.run('shell', 'rm', '-f', STAGING, timeout=30, required=False)
    receipt['deviceSha256After'] = _device_sha(device, path)
    _ensure(receipt['deviceSha256After'] == receipt['localSha256'],
            f'The device did not keep the seeded userdata.db: {receipt["deviceSha256After"]} != {receipt["localSha256"]}')
    _ensure(_file_mode(device, path) == receipt['fileMode'] and _inode(device, path) == receipt['inode'],
            'Writing userdata.db changed its owner, mode or inode')
    with TemporaryDirectory(prefix='nodescale-upgrade-') as folder:
        userdata, master_path = _pull_both(device, root, folder)
        receipt['rows'], receipt['retiredUses'] = read_rows(userdata, profile['predecessorPackage']['retiredSuit'])
        receipt['masterdata'] = _master_receipt(master_path, profile, receipt['rows'])
    return receipt


def read(device, root, profile, pins):
    """The synthetic player's rows after the profile's pack was installed over the predecessor."""
    path = f'{root}/userdata.db'
    result = {'fileMode': _file_mode(device, path), 'inode': _inode(device, path), 'sideFiles': _side_files(device, path),
              'deviceSha256': _device_sha(device, path)}
    with TemporaryDirectory(prefix='nodescale-upgrade-') as folder:
        userdata, master_path = _pull_both(device, root, folder)
        _ensure(sha256(userdata.read_bytes()).hexdigest() == result['deviceSha256'],
                'userdata.db changed while it was copied')
        result['rows'], result['retiredUses'] = read_rows(userdata, profile['predecessorPackage']['retiredSuit'])
        result['masterdata'] = _master_receipt(master_path, profile, result['rows'])
    result['liveId'] = pins['liveId']
    return result
