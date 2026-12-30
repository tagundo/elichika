"""The installed catalog stores its exact inputs so later corrections touch only owned rows."""
from contextlib import closing
from pathlib import Path
from collections import Counter
import stat, time
import archive_profile_download as archive
import os,hashlib,json,tempfile,sqlite3,zipfile,shutil,zlib
from adminui.tools.sifac_android_data import package_data


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(info):
    return json.dumps(info,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()


def revision(info):
    return hashlib.sha256(encode(info)).hexdigest()


def previous(db,info,*,repair=False):
    from adminui.tools.sifac_common import groups
    ids=set(groups(info))
    existing={r[0] for r in db.execute('SELECT live_id FROM m_live WHERE live_id IN ('+','.join('?'*len(ids))+')',list(ids))}
    found=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='_elichika_sifac_bank'").fetchone()
    if not found and not existing:return None
    if not found:
        raise ValueError('SIFAC 기존 곡과 번호가 겹칩니다. 기존 파일과 편성을 보존하고 다운로드 전에 중단했습니다. 겹친 곡 '+
                         ', '.join('%04d'%(k-93000) for k in sorted(existing)))
    need(found and 'snapshot' in {r[1] for r in db.execute('PRAGMA table_info(_elichika_sifac_bank)')},
         'SIFAC 설치 스냅샷이 없습니다. 삭제 전 백업을 보존하세요.')
    rows=db.execute('SELECT id,snapshot FROM _elichika_sifac_bank').fetchall()
    need(len(rows)==1,'Unexpected installation marker')
    key,blob=rows[0]
    raw=zlib.decompress(blob)
    need(hashlib.sha256(raw).hexdigest()==key,'Invalid installation record')
    old=json.loads(raw)
    need(old['schema']==info['schema'] and set(groups(old))==ids,'Incompatible release')
    absent=missing_ids(db,old)
    if absent:
        label=', '.join('%04d'%(x-93000)for x in sorted(absent))
        need(repair,'SIFAC 곡 또는 무대 등록 누락 '+label+' · SIFAC · 65곡 / 무대 30개 화면에서 복구를 누르세요.')
        check_missing(db,old,key,info)
    return old


def verify_file(p,h,size):
    if not p.is_file() or p.is_symlink() or p.stat().st_size!=size:return False
    m=hashlib.sha256()
    with p.open('rb') as src:
        for block in iter(lambda:src.read(1<<20),b''):m.update(block)
    return m.hexdigest()==h


def installed_path(root, rel):
    """Where an installed file is: sifac_charts keeps a song's own Advanced chart aside for a converted one."""
    if rel.startswith('assets/stages/'):
        from sifac_units import places
        return places(root, rel)[0]
    return root / rel


def select_units(root,info,old,report=None):
    seen=set()
    for unit in info['units']:
        wanted=[]
        for rel in unit['members']:
            need(rel not in seen,'Duplicate unit member')
            seen.add(rel)
            kind,_,h,size=info['files'][rel]
            dest=installed_path(root,rel)
            need(kind==unit['kind'] and dest.resolve()==dest and root in dest.parents,rel)
            if not verify_file(dest,h,size):
                if dest.exists():
                    before=(old or {}).get('files',{}).get(rel)
                    need(before and verify_file(dest,*before[2:]),'Unrecognized file. Kept '+rel)
                wanted.append(rel)
        if wanted:yield unit,wanted
        elif report:report.verified(unit,"설치 파일 재사용")
    need(seen==set(info['files']),'Incomplete manifest')


class Transfer(archive.Progress):
    """Use the SIFAS retry loop with absolute file offsets, including a retained .part."""
    def __init__(self, report, unit, stopped):
        super().__init__(None, stopped)
        self.report, self.unit = report, unit
        self.window = None

    def check(self):
        if self.cancelled():
            raise archive.Cancelled()

    def position(self, count):
        now = time.monotonic()
        if self.window is None or count < self.window[0]:
            self.window = count, now
        elapsed = now - self.window[1]
        speed = (count - self.window[0]) / elapsed if elapsed > .5 else None
        self.report.position(self.unit, count, speed)

    def retry(self, attempt, limit, pause, reason):
        self.window = None
        self.report.retry(self.unit, attempt, limit, pause, reason)


def transfer(http, item, unit, folder, report, stopped):
    url = archive.archive_url(item, unit['file'])
    target = folder / unit['file']
    if verify_file(target, unit['sha256'], unit['size']):
        return target, False
    part = folder / (unit['file'] + '.part')
    if part.exists():
        need(part.is_file() and not part.is_symlink(), 'Invalid partial download')
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0)
    with os.fdopen(os.open(part, flags, 0o600), 'r+b') as out:
        st = os.fstat(out.fileno())
        need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, 'Unsafe partial file')
        progress = Transfer(report, unit, stopped)
        archive.fetch(http, url, out, unit['size'], progress, size=unit['size'],
                      sha256=unit['sha256'], label=unit['code'], resume=True)
        progress.check()
    os.replace(part, target)
    from sifac_stage_library import _fsync_directory
    _fsync_directory(folder)
    return target, True


def prepare(root,info,job,old):
    HOSTS = {'songs': 'elichika-sifac-songs', 'stages': 'elichika-sifac-stages'}
    from adminui.tools.sifac_progress import Progress,connections
    from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
    from threading import Event
    lib=archive
    report=Progress(job,info)
    workers=connections(root)
    need(len(set(u['file'] for u in info['units']))==len(info['units']) and
         len(set(u['code'] for u in info['units']))==len(info['units']),'Repeated download target')
    offline=root/'.sifac-incoming'
    need(offline.resolve()==offline,'Invalid cache')
    offline.mkdir(mode=0o700,exist_ok=True)
    plan=[]
    pending=[]
    for unit,members in select_units(root,info,old,report):
        if job.should_stop():raise lib.Cancelled()
        name=unit['file']
        need(Path(name).name==name and not any((offline/(name+s)).is_symlink() for s in ('','.part')),'Unsafe download path')
        if unit['kind']=='stages':need(len(unit['members'])==1,'Stage count')
        # A completed song ZIP is discarded as soon as it has been unpacked.
        # On a retry check its individually hashed outputs before scheduling network IO.
        uncached=[]
        for rel in members:
            _,_,h,size=info['files'][rel]
            cache=offline/(name if unit['kind']=='stages' else h)
            need(cache.parent==offline and not cache.is_symlink(),'Unsafe cache path')
            if verify_file(cache,h,size):
                pending.append((cache,root/rel,h,size))
            else:
                uncached.append(rel)
        if uncached:plan.append((unit,uncached))
        else:report.verified(unit,"받아 둔 파일 검증 완료")
    total=sum(u['size'] for u,_ in plan)
    report.total=total
    report.workers=min(workers,len(plan))
    job.log('SIFAC · %d / %d · %.2f MiB · 동시 다운로드 %d개'%(len(plan),len(info['units']),total/(1<<20),report.workers))
    if job.should_stop():raise lib.Cancelled()
    if not plan:
        report.show('자료 검증 완료')
        return pending
    # No two workers may write the same incoming file, including equal digests.
    keys=[k for u,_ in plan for k in (u['file'],u['file']+'.part')]
    keys.extend(info['files'][r][2] for u,members in plan if u['kind']=='songs' for r in members)
    need(len(keys)==len(set(keys)),'Overlapping cache paths')
    report.ceiling = report.workers
    http = archive.public_http()
    cancel=Event()
    def stopped():return cancel.is_set() or job.should_stop()
    def receive(unit,members):
        result=[]
        if stopped():raise lib.Cancelled()
        report.start(unit,offline)
        src, fresh = transfer(http, HOSTS[unit['kind']], unit, offline, report, stopped)
        need(verify_file(src,unit['sha256'],unit['size']),'Invalid downloaded unit')
        if unit['kind']=='stages':
            need(len(unit['members'])==1,'Stage count')
            rel,=members
            result.append((src,root/rel,*info['files'][rel][2:]))
            report.verified(unit,"다운로드 검증 완료" if fresh else "저장 파일 검증 완료")
            return result
        with zipfile.ZipFile(src) as z:
            need(z.namelist()==unit['members'],'Unexpected song archive')
            for rel in members:
                if stopped():raise lib.Cancelled()
                _,_,h,size=info['files'][rel]
                entry=z.getinfo(rel)
                need(entry.compress_type==zipfile.ZIP_STORED and entry.file_size==size,'Invalid song content')
                out=offline/h
                if not verify_file(out,h,size):
                    with tempfile.TemporaryDirectory(dir=offline) as tmp:
                        tmpfile=Path(tmp)/'content'
                        with z.open(entry) as f,tmpfile.open('xb') as o:shutil.copyfileobj(f,o,1<<20)
                        need(verify_file(tmpfile,h,size),rel)
                        os.replace(tmpfile,out)
                result.append((out,root/rel,h,size))
        src.unlink()
        report.verified(unit,"다운로드 검증 완료" if fresh else "저장 파일 검증 완료")
        return result
    results = [None] * len(plan)
    failures = []
    next_row = 0
    active = {}
    with ThreadPoolExecutor(max_workers=report.workers, thread_name_prefix='sifac') as pool:
        try:
            while active or next_row < len(plan):
                if stopped():
                    raise lib.Cancelled()
                while next_row < len(plan) and len(active) < report.limit():
                    active[pool.submit(receive, *plan[next_row])] = next_row
                    next_row += 1
                done, _ = wait(active, return_when=FIRST_COMPLETED)
                for task in done:
                    i = active.pop(task)
                    try:
                        results[i] = task.result()
                    except archive.StorageError:
                        raise
                    except archive.DownloadError as error:
                        unit = plan[i][0]
                        failures.append(unit['code'])
                        report.failed(unit, str(error))
        except BaseException:
            cancel.set()
            for task in active:
                task.cancel()
            raise
    if stopped():
        raise lib.Cancelled()
    if failures:
        raise lib.DownloadError('다운로드 미완료 %d개 (%s). 완료한 자료는 보존했습니다. 다시 실행하면 남은 파일을 이어받습니다.' %
                                (len(failures), ', '.join(sorted(failures))))
    for rows in results:pending.extend(rows)
    need(report.amount==total and report.counts==report.totals,'Incomplete verification')
    report.show('자료 검증 완료')
    return pending


def changes(db,url,info,old):
    from mv_studio_manage import _recount_main
    prior=old['tables'] if old else {}
    if old:need(prior.keys()==info['tables'].keys(),'Catalog layout changed')
    for i,(name,tables) in enumerate(info['tables'].items()):
        if old:
            allowed={'stage_effect'} if name in ('asset_a_ko.db','asset_a_en.db','asset_a_zh.db') else set()
            need(prior[name].keys()<=tables.keys() and tables.keys()-prior[name].keys()<=allowed,'Catalog table changed')
        if prior.get(name)==tables:continue
        schema='main' if name=='masterdata.db' else 'db'+str(i)
        if schema!='main' and schema not in {r[1] for r in db.execute('PRAGMA database_list')}:
            db.execute('ATTACH DATABASE ? AS '+schema,(url(name),))
        for table,(cols,records) in tables.items():
            prev,earlier=prior.get(name,{}).get(table,(cols,[]))
            need(prev==cols,'Unexpected column layout')
            if earlier==records:continue
            qualified=schema+'."'+table+'"'
            fields=','.join('"'+c+'"' for c in cols)
            cond=' AND '.join('"'+c+'" IS ?' for c in cols)
            before=Counter(map(tuple,earlier))
            after=Counter(map(tuple,records))
            selected={}
            if table=='m_live_3d_asset' and earlier:
                primary=cols.index('id')
                existing={r[primary] for r in earlier}
                for row in records:
                    key=row[primary]
                    anchor=key//100*100+1
                    if key in existing or anchor not in existing:continue
                    saved=db.execute('SELECT live_stage_master_id FROM m_live_3d_asset WHERE id=?',(anchor,)).fetchone()
                    need(saved,'Missing SIFAC stage assignment')
                    selected[key]=saved[0]
            for row in (before-after).elements():
                if table=='m_live_3d_asset':
                    row=list(row)
                    key=row[cols.index('id')]
                    pick=db.execute('SELECT live_stage_master_id FROM m_live_3d_asset WHERE id=?',(key,)).fetchone()
                    need(pick,'Missing song')
                    selected[key]=row[cols.index('live_stage_master_id')]=pick[0]
                need(db.execute('DELETE FROM '+qualified+' WHERE '+cond,row).rowcount==1,'Modified local row '+table)
            sql='INSERT INTO '+qualified+' ('+fields+') VALUES ('+','.join('?'*len(cols))+')'
            for row in (after-before).elements():
                if table=='m_live_3d_asset' and row[cols.index('id')] in selected:
                    row=list(row)
                    row[cols.index('live_stage_master_id')]=selected[row[cols.index('id')]]
                db.execute(sql,row)
        if name.startswith('asset_a_'):_recount_main(db,schema)


def _verified_copy(source, destination, digest, size):
    """Build a replacement locally, never exposing an incomplete file."""
    from mv_studio_manage import _copy_file
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        staging = Path(tmp) / 'verified'
        _copy_file(source, staging)
        need(verify_file(staging, digest, size), 'Invalid staged copy ' + destination.name)
        identity = staging.stat()
        os.replace(staging, destination)
        return identity


def _install_one(root, old, src, dst, h, size, undo):
    """The server is stopped and the maintenance guard owns the private app tree."""
    import errno
    rel = dst.relative_to(root).as_posix()
    dst = installed_path(root, rel)
    need(src.parent == root / '.sifac-incoming' and src.resolve() == src, 'Invalid incoming path')
    need(dst.resolve() == dst and root in dst.parents, 'Unexpected destination')
    dst.parent.mkdir(exist_ok=True, parents=True)
    saved = None
    if dst.exists():
        before = (old or {}).get('files', {}).get(rel)
        need(before and verify_file(dst, *before[2:]), 'Concurrent change ' + rel)
        history = root / '.sifac-previous'
        need(history.resolve() == history, 'Unexpected backup path')
        history.mkdir(exist_ok=True, mode=0o700)
        saved = history / before[2]
        need(saved.parent == history and not saved.is_symlink(), 'Unexpected backup file')
        if not saved.exists():
            _verified_copy(dst, saved, *before[2:])
        need(verify_file(saved, *before[2:]), 'Missing rollback file')
    identity = src.stat()
    moved = True
    try:
        # Android may deny hard links even inside files/. This needs no duplicate bank.
        os.replace(src, dst)
    except OSError as error:
        if error.errno not in (errno.EPERM, errno.EACCES, errno.EXDEV):
            raise
        # A volume boundary or rename restriction may still permit local writes.
        identity = _verified_copy(src, dst, h, size)
        moved = False
    undo.append((src, dst, saved, identity, moved, h, size))


def _rollback(undo):
    errors = []
    for src, dst, saved, identity, moved, h, size in reversed(undo):
        try:
            need(not dst.is_symlink() and os.path.samestat(dst.stat(), identity),
                 'Changed installation file ' + dst.name)
            if moved:
                need(not os.path.lexists(src), 'Unexpected incoming file ' + src.name)
                os.replace(dst, src)
            elif saved is None:
                dst.unlink()
            if saved is not None:
                os.replace(saved, dst)
        except (OSError, ValueError) as error:
            errors.append((dst.name, error))
    if errors:
        raise RuntimeError('설치 원복 확인 필요 · %d개 · %s' %
                           (len(errors), errors[0][0])) from errors[0][1]


def apply(root,info,pending,receipt=None,*,repair=False):
    from adminui.tools.sifac_common import connect
    db,url=connect(root)
    undo=[]
    key=revision(info)
    with closing(db):
        db.row_factory=sqlite3.Row
        try:
            with db:
                db.execute('BEGIN IMMEDIATE')
                old=previous(db,info,repair=repair)
                if repair:
                    need(old,'SIFAC 설치 기록이 없습니다.')
                    fill_missing(db,url,old,info)
                changed=not old or revision(old)!=key
                if not old:
                    db.execute('CREATE TABLE IF NOT EXISTS _elichika_mv_studio_song(live_id INTEGER PRIMARY KEY,source_live_id INTEGER NOT NULL,asset_3d_id INTEGER NOT NULL,title TEXT NOT NULL)')
                    db.execute('CREATE TABLE _elichika_sifac_song(live_id INTEGER PRIMARY KEY,build INTEGER NOT NULL,source_digest TEXT NOT NULL,program_digest TEXT NOT NULL)')
                    db.execute('CREATE TABLE _elichika_sifac_bank(id TEXT PRIMARY KEY,snapshot BLOB NOT NULL)')
                if changed:
                    changes(db,url,info,old)
                    db.execute('DELETE FROM _elichika_sifac_bank')
                    db.execute('INSERT INTO _elichika_sifac_bank VALUES(?,?)',(key,zlib.compress(encode(info))))
                _verify_mv_selection(db,root,info)
                from adminui.tools.sifac_common import groups,read_slots
                for live in groups(info):
                    remember_slots(db,key,live,read_slots(db,info,live))
                _install_stage_effect(db,root,url,info,undo)
                for src,dst,h,size in pending:
                    rel=dst.relative_to(root).as_posix()
                    need(info['files'][rel][2:]==[h,size] and verify_file(src,h,size),'Changed download '+src.name)
                    _install_one(root, old, src, dst, h, size, undo)
                _install_gaze(db,root,info,undo)
                verified=_install_bodies(db,root,info,undo)
                from mv_studio_manage import _fsync_dir
                for folder in {path.parent for src,dst,*_ in undo for path in (src,dst)}:
                    _fsync_dir(folder)
        except BaseException:
            _rollback(undo)
            raise
    # After commit only discard redundant, verified fallback copies.
    for src,dst,saved,identity,moved,h,size in undo:
        if not moved:
            try:
                if verify_file(src,h,size) and os.path.samestat(dst.stat(),identity):
                    src.unlink()
            except OSError:
                pass
    if receipt is not None:
        receipt.update(before=old, verified=verified, written={dst.relative_to(root).as_posix() for _,dst,*_ in undo})
    return changed

def _verify_mv_selection(db,root,info):
    """Run inside the installation transaction, before moving any media."""
    from mv_studio_manage import sync_difficulty_aliases
    ids={r[0] for r in info['tables']['masterdata.db']['_elichika_sifac_song'][1]}
    need(len(ids)==65,'Incomplete SIFAC song set')
    # Files of converted charts that a restored database does not know do not keep the chartless rows out.
    from sifac_catalog import code_of
    from sifac_install import _converted
    converted = _converted(root, 'gl', map(code_of, ids))
    sync_difficulty_aliases(db, root, ids, converted=converted)
    for live in sorted(ids):
        asset=live*100+1
        slots=[tuple(row) for row in db.execute(
            'SELECT mv.position,mv.live_stage_master_id,b.id FROM m_live_mv mv '
            'JOIN m_live_stage s ON s.id=mv.live_stage_master_id '
            'JOIN m_live_3d_asset b ON b.id=mv.live_3d_asset_master_id '
            'JOIN m_live_stage actual ON actual.id=b.live_stage_master_id '
            'WHERE mv.live_id=? ORDER BY mv.position',(live,))]
        need(slots==[(1,1000702,asset+1),(2,1000801,asset),(3,1000601,asset+2)],
             f'SIFAC {live-93000:04d} · MV 무대 칸 1, 2, 3을 확인할 수 없습니다.')
        from adminui.tools.sifac_common import read_slots
        read_slots(db,info,live)
        levels=[tuple(row) for row in db.execute(
            'SELECT live_difficulty_type,live_3d_asset_master_id FROM m_live_difficulty '
            'WHERE live_id=? AND live_difficulty_type IN (10,20,30) ORDER BY live_difficulty_type',(live,))]
        need(levels==[(10,asset),(20,asset),(30,asset)],
             f'SIFAC {live-93000:04d} · 초급, 중급, 고급 등록을 확인할 수 없습니다.')

_FX_PACK='mvstudio_cb3b1c46dded9b1d_f65908796b1c'
_FX_DIGEST='cb3b1c46dded9b1df65908796b1c8bc6074c6bea52dfcf27693bdad4bbce4d2d'

def _install_stage_effect(db,root,url,info,undo):
    """Restore one verified neutral prefab used by every 3D live. Keep existing stage picks."""
    import base64
    NEUTRAL = package_data()["neutral"]
    from mv_studio_manage import _package_version
    live_rows=list(db.execute('SELECT b.id,b.stage_effect_asset_path FROM _elichika_sifac_song s JOIN m_live_3d_asset b ON b.id BETWEEN s.live_id*100+1 AND s.live_id*100+3'))
    need(len(live_rows)==195 and len({r[1] for r in live_rows if r[1]})==65,'Missing SIFAC stage effects')
    attached={r[1] for r in db.execute('PRAGMA database_list')}
    for lang in ('ko','en','zh'):
        name=f'asset_a_{lang}.db'
        schema='db'+str(list(info['tables']).index(name))
        if schema not in attached:
            db.execute('ATTACH DATABASE ? AS '+schema,(url(name),))
        need(db.execute(f'SELECT count(*) FROM {schema}.m_asset_pack WHERE pack_name=?',(_FX_PACK,)).fetchone()[0]==1,'Missing SIFAC pack')
        for live,key in live_rows:
            package='live:'+str(live)
            effect=db.execute(f'SELECT pack_name,head,size,key1,key2 FROM {schema}.stage_effect WHERE asset_path=?',(key,)).fetchone()
            need(effect and tuple(effect)==(_FX_PACK,0,3069,0,0),f'Missing stage effect {live}/{lang}')
            rows=db.execute(f'SELECT pack_name,file_size FROM {schema}.m_asset_package_mapping WHERE package_key=?',(package,)).fetchall()
            head=db.execute(f'SELECT version,pack_num FROM {schema}.m_asset_package WHERE package_key=?',(package,)).fetchone()
            need(head and tuple(head)==(_package_version(rows),len(rows)) and sum(tuple(r)==(_FX_PACK,3069) for r in rows)==1,f'Invalid SIFAC package {live}/{lang}')
    dst=root/'static'/_FX_PACK
    need(dst.resolve()==dst and root in dst.parents,'Invalid stage effect path')
    if verify_file(dst,_FX_DIGEST,3069):return
    need(not os.path.lexists(dst),'Existing stage effect differs. Preserved.')
    offline=root/'.sifac-incoming'
    need(offline.resolve()==offline,'Invalid cache')
    offline.mkdir(mode=0o700,exist_ok=True)
    src=offline/_FX_DIGEST
    if not verify_file(src,_FX_DIGEST,3069):
        need(not os.path.lexists(src),'Unexpected effect cache file')
        raw=base64.b64decode(NEUTRAL,validate=True)
        need(len(raw)==3069 and hashlib.sha256(raw).hexdigest()==_FX_DIGEST,'Invalid bundled neutral effect')
        with tempfile.TemporaryDirectory(dir=offline) as folder:
            tmp=Path(folder)/'effect'
            with tmp.open('xb') as out:
                out.write(raw)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp,src)
    _install_one(root,None,src,dst,_FX_DIGEST,3069,undo)

def _install_gaze(db,root,info,undo):
    """Rebuild verified packs locally from original downloads, preserving gaze and lip corrections."""
    import base64
    from live_install_core import encrypt_bytes
    patches=json.loads(zlib.decompress(base64.b64decode(package_data()['gaze'], validate=True)))
    need(len(patches)==65,'Incomplete timeline patch')
    offline=root/'.sifac-incoming'
    need(offline.resolve()==offline,'Invalid cache')
    offline.mkdir(mode=0o700,exist_ok=True)
    for song,(path,old,new,digest,size,ops) in patches.items():
        pid='live:'+str((93000+int(song))*100+1)
        for lang in ('ko','en','zh'):
            schema='db'+str(list(info['tables']).index('asset_a_'+lang+'.db'))
            rows=db.execute(f'SELECT t.pack_name,t.size FROM {schema}.live_timeline t '
                f'JOIN {schema}.m_asset_package_mapping m ON m.pack_name=t.pack_name AND m.file_size=t.size '
                f'JOIN {schema}.m_asset_pack p ON p.pack_name=t.pack_name '
                'WHERE t.asset_path=? AND m.package_key=?',(path,pid))
            need([tuple(r) for r in rows]==[(new,size)],'Missing patched timeline '+song+'/'+lang)
        dst=root/'static'/new
        need(dst.resolve()==dst and root in dst.parents,'Invalid timeline destination')
        if verify_file(dst,digest,size):continue
        need(not os.path.lexists(dst),'Existing timeline differs. Preserved '+song)
        src=offline/digest
        if not verify_file(src,digest,size):
            need(not os.path.lexists(src),'Unexpected timeline cache '+song)
            original=root/'static'/old
            need(original.resolve()==original and verify_file(original,*info['files']['static/'+old][2:]),'Timeline source mismatch '+song)
            plain=encrypt_bytes(original.read_bytes())
            result=encrypt_bytes(b''.join(base64.b64decode(op,validate=True) if isinstance(op,str)
                else plain[op[0]:op[0]+op[1]] for op in ops))
            need(len(result)==size and hashlib.sha256(result).hexdigest()==digest,'Timeline patch mismatch '+song)
            with tempfile.TemporaryDirectory(dir=offline) as folder:
                tmp=Path(folder)/'timeline'
                with tmp.open('xb') as out:
                    out.write(result)
                    out.flush()
                    os.fsync(out.fileno())
                os.replace(tmp,src)
        _install_one(root,None,src,dst,digest,size,undo)

def _write_stage(original, out, ops, literal, mask):
    """Copy unchanged UnityFS blocks in 512 KiB pieces, shifting the same game stream."""
    total=cursor=0
    literal_hash=hashlib.sha256()
    with original.open('rb') as source:
        for start,length in ops:
            if start>=0:source.seek(start)
            for step in range(0,length,524288):
                n=min(length-step,524288)
                if start<0:
                    chunk=literal.read(n)
                    need(len(chunk)==n,'Truncated shared stage patch')
                    literal_hash.update(chunk)
                    value=int.from_bytes(chunk,'little')
                    cursor+=n
                else:
                    raw=source.read(n)
                    need(len(raw)==n,'Truncated shared stage')
                    value=int.from_bytes(raw,'little') ^ int.from_bytes(mask[start+step:start+step+n],'little')
                value^=int.from_bytes(mask[total:total+n],'little')
                out.write(value.to_bytes(n,'little'))
                total+=n
    need(not literal.read(1),'Unexpected shared stage data')
    return cursor,literal_hash.hexdigest()

def _read_stage_patch(code,original,out,ops,digest,mask):
    from adminui.tools.sifac_android_data import installed_apk
    path='assets/sifac-patches/'+code+'.diff'
    size=sum(n for i,n in ops if i<0)
    with zipfile.ZipFile(installed_apk()) as apk:
        need(sum(x.filename==path for x in apk.infolist())==1,'Missing or duplicate shared stage patch')
        entry=apk.getinfo(path)
        need(entry.file_size==size,'Invalid shared stage patch size')
        with apk.open(entry) as patch:
            need(_write_stage(original,out,ops,patch,mask)==(size,digest),'Shared stage patch mismatch')


def _install_bodies(db,root,info,undo):
    from live_install_core import manipulate_file
    patches=package_data()['stages']
    need(len(patches)==30,'Incomplete shared stage patch')
    offline=root/'.sifac-incoming'
    need(offline.resolve()==offline,'Invalid stage cache')
    offline.mkdir(mode=0o700,exist_ok=True)
    mask=None
    for code,(path,old,new,digest,size,ops,literal) in patches.items():
        pid='live:'+str(1900000000+int(code[2:]))
        for lang in ('ko','en','zh'):
            schema='db'+str(list(info['tables']).index('asset_a_'+lang+'.db'))
            rows=db.execute(f'SELECT t.pack_name,t.size FROM {schema}.stage t '
                f'JOIN {schema}.m_asset_package_mapping m ON m.pack_name=t.pack_name AND m.file_size=t.size '
                f'JOIN {schema}.m_asset_pack p ON p.pack_name=t.pack_name '
                'WHERE t.asset_path=? AND m.package_key=?',(path,pid))
            need([tuple(r) for r in rows]==[(new,size)],'Missing shared stage '+code+'/'+lang)
        dst=root/'static'/new
        need(dst.resolve()==dst and root in dst.parents,'Invalid stage destination')
        if verify_file(dst,digest,size):continue
        need(not os.path.lexists(dst),'Existing stage differs. Preserved '+code)
        src=offline/digest
        if not verify_file(src,digest,size):
            need(not os.path.lexists(src),'Unexpected stage cache '+code)
            original=root/'static'/old
            need(original.resolve()==original and verify_file(original,*info['files']['static/'+old][2:]),'Stage source mismatch '+code)
            if mask is None:
                limit=max(max(row[4],info['files']['static/'+row[1]][3]) for row in patches.values())
                mask=memoryview(bytearray(limit))
                manipulate_file(mask.obj,12345,0,0)
            with tempfile.TemporaryDirectory(dir=offline) as folder:
                tmp=Path(folder)/'stage'
                with tmp.open('xb') as out:
                    _read_stage_patch(code,original,out,ops,literal,mask)
                    out.flush()
                    os.fsync(out.fileno())
                need(verify_file(tmp,digest,size),'Stage patch mismatch '+code)
                os.replace(tmp,src)
        _install_one(root,None,src,dst,digest,size,undo)
    return {k:row[3][:10] for k,row in patches.items()}

# A missing tab or its 3D row does not remove m_live. Compare against the pinned
# installation, which can have either one shared row or three independent rows.
def missing_ids(db,info):
    from adminui.tools.sifac_common import groups
    ids=set(groups(info))
    placeholders=','.join('?'*len(ids))
    table=info['tables']['masterdata.db']
    missing=ids-{r[0] for r in db.execute('SELECT live_id FROM m_live WHERE live_id IN ('+placeholders+')',list(ids))}
    slots={(r[0],r[1]) for r in db.execute('SELECT live_id,position FROM m_live_mv WHERE live_id IN ('+placeholders+')',list(ids))}
    cols,rows=table.get('m_live_mv',([],[]))
    for row in rows:
        live=row[cols.index('live_id')]
        if (live,row[cols.index('position')]) not in slots:missing.add(live)
    for name,key in [('m_live_3d_asset','id'),('m_live_difficulty','live_difficulty_id')]:
        cols,rows=table.get(name,([],[]))
        if not rows:continue
        index=cols.index(key)
        keys=[row[index] for row in rows]
        found={r[0] for r in db.execute('SELECT '+key+' FROM '+name+' WHERE '+key+' IN ('+','.join('?'*len(keys))+')',keys)}
        for row in rows:
            if row[index] not in found:
                missing.add(row[index]//100 if name=='m_live_3d_asset' else row[cols.index('live_id')])
    return missing


def remember_slots(db,key,live,numbers):
    # Called only after verification and inside the same transaction as the edit.
    need(db.in_transaction,'Stage selections require a transaction')
    db.execute('CREATE TABLE IF NOT EXISTS _elichika_sifac_stage_choices_v1('
               'live_id INTEGER PRIMARY KEY,revision TEXT NOT NULL,hall INTEGER NOT NULL,'
               'outdoor INTEGER NOT NULL,special INTEGER NOT NULL)')
    args=(key,*numbers,live)
    updated=db.execute('UPDATE _elichika_sifac_stage_choices_v1 SET revision=?,hall=?,outdoor=?,special=? WHERE live_id=?',args)
    if not updated.rowcount:
        db.execute('INSERT INTO _elichika_sifac_stage_choices_v1(revision,hall,outdoor,special,live_id) VALUES(?,?,?,?,?)',args)


def saved_stages(db,old):
    from adminui.tools.sifac_common import groups,stage_numbers
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='_elichika_sifac_stage_choices_v1'").fetchone():
        return {}
    valid=set(stage_numbers(old))
    group=groups(old)
    saved={}
    for live,hall,outdoor,special in db.execute('SELECT live_id,hall,outdoor,special FROM _elichika_sifac_stage_choices_v1 WHERE revision=?',(revision(old),)):
        if live not in group:continue
        for suffix,n in enumerate((outdoor,hall,special),1):
            saved[live*100+suffix]=1900000000+n if type(n)==int and n in valid and (n>=100)==(group[live]>=100) else None
    return saved


def check_missing(db,old,key,info):
    ids=missing_ids(db,old)
    if not ids:return
    label=', '.join('%04d'%(n-93000) for n in sorted(ids))
    need(key in package_data()['revisions'] or key==revision(info),
         'SIFAC 누락 곡 '+label+' · 이전 설치본 확인 필요. DB를 변경하지 않았습니다.')
    cols,rows=old['tables']['masterdata.db']['_elichika_sifac_song']
    for live in ids:
        expected=next(row for row in rows if row[0]==live)
        proof=db.execute('SELECT live_id,build,source_digest,program_digest FROM _elichika_sifac_song WHERE live_id=?',(live,)).fetchall()
        need([list(x) for x in proof]==[expected],'SIFAC 소유 기록 불일치 · '+str(live))
        for table in ('_elichika_mv_song_pack_install','_elichika_mv_song_pack_receipt','_elichika_mv_song_pack_removal'):
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                need(not db.execute('SELECT 1 FROM '+table+' WHERE live_id=? LIMIT 1',(live,)).fetchone(),
                     'SIFAC 번호 충돌 · '+str(live)+' · 개별 MV 기록 보존')


def fill_missing(db,url,old,info):
    # Write only missing rows from a pinned previous release in the current transaction.
    # Leave local stage selections in place. A conflicting key must roll the transaction back.
    from mv_studio_manage import _recount_main
    need(db.in_transaction,'Recovery needs an active transaction')
    ids=missing_ids(db,old)
    if not ids:return
    check_missing(db,old,revision(old),info)
    saved=saved_stages(db,old)
    for i,(name,tables) in enumerate(old['tables'].items()):
        schema='main' if name=='masterdata.db' else 'db'+str(i)
        if schema!='main':db.execute('ATTACH DATABASE ? AS '+schema,(url(name),))
        for table,(cols,records) in tables.items():
            if not records:continue
            q=schema+'."'+table+'"'
            fields=','.join('"'+c+'"' for c in cols)
            cond=' AND '.join('"'+c+'" IS ?' for c in cols)
            sql='INSERT OR ABORT INTO '+q+' ('+fields+') VALUES ('+','.join('?'*len(cols))+')'
            for row in records:
                if table=='m_live_3d_asset':
                    prior=db.execute('SELECT live_stage_master_id FROM m_live_3d_asset WHERE id=?',(row[0],)).fetchone()
                    if prior or row[0] in saved:
                        stage=prior[0] if prior else saved[row[0]]
                        need(stage is not None,'복구용 무대 지정 기록을 확인하세요. 기존 자료를 보존합니다.')
                        row=list(row);row[cols.index('live_stage_master_id')]=stage
                if db.execute('SELECT 1 FROM '+q+' WHERE '+cond+' LIMIT 1',row).fetchone():continue
                try:db.execute(sql,row)
                except sqlite3.IntegrityError as exc:
                    raise ValueError('SIFAC 복구 중 충돌 · '+table+' · 기존 자료 보존') from exc
        if name.startswith('asset_a_'):_recount_main(db,schema)
    need(not missing_ids(db,old),'SIFAC 복구 미완료')
