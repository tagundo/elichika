"""Track independent Archive.org files. Only the caller can commit catalog changes."""
from collections import Counter
from threading import Lock
import time, json

def connections(root):
    from archive_profile_download import DEFAULT_WORKERS, MAX_WORKERS
    path = root / 'config.json'
    if not path.exists():
        return DEFAULT_WORKERS
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1048576:
        raise ValueError('config.json 파일을 확인해 주세요.')
    config = json.loads(path.read_text('utf8'))
    if not isinstance(config, dict):
        raise ValueError('config.json 형식을 확인해 주세요.')
    n = config.get('archive_connections')
    return max(1, min(MAX_WORKERS, n)) if type(n) is int else DEFAULT_WORKERS

class Progress:
    def __init__(self, job, info):
        self.job = job
        self.lock = Lock()
        self.counts = Counter()
        self.amount = self.total = self.workers = 0
        self.good = self.failures = self.ceiling = 0
        self.active = {}
        self.sent = 0
        self.totals = Counter(u['kind'] for u in info['units'])
        self.titles = {}
        entry = info.get('tables', {}).get('masterdata.db', {}).get('_elichika_mv_studio_song')
        if entry:
            cols, rows = entry
            for row in rows:
                code = '%04d' % (row[cols.index('live_id')]-93000)
                self.titles[code] = row[cols.index('title')].removesuffix(' (SIFAC '+code+')')
        self.show('기존 파일 확인 중')

    def label(self, u):
        k = u['code']
        if u['kind'] == 'stages':
            return '무대 '+k
        return '곡 '+k+' '+self.titles.get(k, '')

    def show(self, phase, force=True):
        now = time.monotonic()
        if not force and now-self.sent < .5:
            return
        self.sent = now
        if self.failures:
            phase += ' · 미완료 %d개' % self.failures
        if self.total:
            self.job.progress(self.amount, self.total)
        if hasattr(self.job,'emit'):
            self.job.emit(dict(type='sifac', phase=phase, total=self.total, done=self.amount,
                 songs=self.counts['songs'], stages=self.counts['stages'],
                 songTotal=self.totals['songs'], stageTotal=self.totals['stages'],
                 workers=self.workers, active=[dict(r) for r in self.active.values()]))

    def start(self, unit, offline):
        key, size = unit['code'], unit['size']
        p = offline/(unit['file']+'.part')
        have = p.stat().st_size if p.is_file() else 0
        phase = '이어받기 요청' if 0 < have < size else '다운로드'
        if have == size or (offline/unit['file']).is_file():
            phase = '저장 파일 확인'
        with self.lock:
            self.active[key] = dict(label=self.label(unit), size=size, done=0, state=phase)
            self.job.log(phase+' · '+self.label(unit)+' · %.2f MiB'%(size/1048576))
            self.show('자료 받는 중')

    def limit(self):
        with self.lock:
            return self.workers

    def position(self, unit, count, speed):
        with self.lock:
            row = self.active[unit['code']]
            if not 0 <= count <= row['size']:
                raise ValueError('Invalid transfer progress')
            self.amount += count - row['done']
            row['done'] = count
            row['state'] = '자료 검증' if count == row['size'] else '다운로드'
            if speed and count < row['size']:
                row['state'] += ' %.2f MiB/s' % (speed / 1048576)
            self.show('자료 받는 중', False)

    def retry(self, unit, attempt, limit, pause, reason):
        with self.lock:
            row = self.active[unit['code']]
            row['state'] = '%d초 후 재시도 %d/%d' % (pause, attempt, limit)
            self.good = 0
            if self.workers > 1:
                self.workers = max(1, self.workers // 2)
                self.job.log('새 요청의 동시 다운로드 한도 조정 · %d개' % self.workers)
            self.job.log('%s · %s · %s · %.2f MiB' %
                         (self.label(unit), reason, row['state'], row['done'] / 1048576))
            self.show('자료 받는 중')

    def failed(self, unit, reason):
        with self.lock:
            self.active.pop(unit['code'], None)
            self.failures += 1
            self.job.log('미완료 · %s · %s' % (self.label(unit), reason))
            self.show('자료 받는 중')

    def verified(self, unit, state):
        with self.lock:
            row = self.active.pop(unit['code'],None)
            if row:
                self.amount += row['size']-row['done']
                self.good += 1
                if self.good >= 8 and self.workers < self.ceiling:
                    self.workers += 1
                    self.good = 0
                    self.job.log('동시 다운로드 한도 복원 · %d개' % self.workers)
            self.counts[unit['kind']] += 1
            self.job.log(state+' · '+self.label(unit))
            self.show('자료 받는 중' if row else '기존 파일 확인 중')
