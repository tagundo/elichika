"""GL independent song and stage bank. The APK pins both the catalog and file digests."""
from contextlib import closing
from pathlib import Path
import base64,hashlib,json,os,sqlite3,zlib
from adminui.tools.sifac import _root
from adminui import serverctl
from adminui.tools.sifac_android_data import package_data
HASH = "121490340c503617b2675e5a55411bce3656e1068088763d22265c6de0959010"

def need(ok,reason):
    if not ok:raise ValueError(reason)

def metadata():
    data=zlib.decompress(base64.b64decode(package_data()["catalog"],validate=True))
    need(hashlib.sha256(data).hexdigest()==HASH,'SIFAC inventory mismatch')
    return json.loads(data)

def connect(root):
    path=root/'assets/db/gl'
    def url(file):
        p=path/file
        need(p.is_file() and p.resolve()==p,'Missing GL catalog '+file)
        return p.as_uri()+'?mode=rw'
    return sqlite3.connect(url('masterdata.db'),uri=True,timeout=4),url

def groups(info):
    cols,entries=info['tables']['masterdata.db']['m_live_3d_asset']
    return {row[cols.index('id')]//100:row[cols.index('live_stage_master_id')]-1900000000 for row in entries}

def stage_numbers(info):
    cols,entries=info['tables']['masterdata.db']['m_live_stage']
    return sorted(row[cols.index('id')]-1900000000 for row in entries)

from adminui.tools.sifac_units import previous,apply,prepare,revision

def registered(db,info):
    state=previous(db,info)
    return state is not None and revision(state)==revision(info)

# Keep the legacy key on Outdoor. The GL music picker and automated exports read that key.
_STAGE_LAYOUT = ((1000702,2),(1000801,1),(1000601,3))
_SLOT_NAMES = ('강당','야외','특별 스테이지')

def read_slots(db,info,live):
    group=groups(info)
    need(live in group,'등록되지 않은 SIFAC 곡입니다.')
    rows=[tuple(r) for r in db.execute(
        'SELECT mv.position,mv.live_stage_master_id,b.id,b.live_stage_master_id,s.stage_model_asset_path '
        'FROM m_live_mv mv JOIN m_live_3d_asset b ON b.id=mv.live_3d_asset_master_id '
        'JOIN m_live_stage s ON s.id=b.live_stage_master_id WHERE mv.live_id=? ORDER BY mv.position',(live,))]
    need([r[:3] for r in rows]==[(i,key,live*100+suffix) for i,(key,suffix) in enumerate(_STAGE_LAYOUT,1)],
         'SIFAC 무대 등록을 확인하세요. 설치 또는 업데이트가 필요합니다.')
    result=tuple(r[3]-1900000000 for r in rows)
    valid=stage_numbers(info)
    need(all(n in valid and (n>=100)==(group[live]>=100) and r[4].startswith('sfbody_st%03d_'%n)
             for n,r in zip(result,rows)),'무대 자료가 올바르지 않습니다.')
    return result

def stage_options(query):
    live=int(query['song'])
    info=metadata()
    db,_=connect(_root().resolve())
    with closing(db),db:
        db.execute('BEGIN')
        need(registered(db,info),'먼저 SIFAC 설치 또는 업데이트를 완료하세요.')
        slots=read_slots(db,info,live)
        return [dict(value=str(n),label=label) for n,label in zip(slots,_SLOT_NAMES)]

def choose_slots(root,info,live,numbers,expected=None):
    group=groups(info)
    valid=stage_numbers(info)
    need(live in group and len(numbers)==3 and all(type(n)==int and n in valid and
         (group[live]>=100)==(n>=100) for n in numbers),'Unavailable stage for this song')
    db,_=connect(root)
    with closing(db),db:
        db.execute('BEGIN IMMEDIATE')
        need(registered(db,info),'Install the common songs first.')
        old=read_slots(db,info,live)
        need(expected is None or tuple(expected)==old or tuple(numbers)==old,
             '다른 작업에서 무대 설정을 변경했습니다. 곡을 다시 선택하세요.')
        changed=0
        for i,(_,suffix) in enumerate(_STAGE_LAYOUT):
            if old[i]==numbers[i]:continue
            count=db.execute('UPDATE m_live_3d_asset SET live_stage_master_id=? WHERE id=? AND live_stage_master_id=?',
                   (1900000000+numbers[i],live*100+suffix,1900000000+old[i])).rowcount
            need(count==1,'무대 저장 중 변경이 감지됐습니다.')
            changed+=1
        need(read_slots(db,info,live)==tuple(numbers),'무대 저장에 실패했습니다.')
        from adminui.tools.sifac_units import remember_slots
        remember_slots(db,revision(info),live,numbers)
        return changed

def choose(root,info,live,number):
    return int(bool(choose_slots(root,info,live,(number,)*3)))

_STAGE_NAMES = {'st001': '스테이지 오브 라이브', 'st002': '학원 체육관', 'st003': '해변', 'st004': '보행자 천국', 'st005': '야외 아레나', 'st006': '나이트 앤 라이트', 'st007': '잔디 공원', 'st008': '메르헨 월드', 'st009': '브로드웨이', 'st011': '그랜드 캐슬', 'st012': '차이나타운', 'st013': '사이버 스페이스', 'st014': '드림 마린호', 'st015': '트윙클 파크', 'st016': '플로럴 가든', 'st017': '나인즈 드림 홀', 'st018': '해변 공원', 'st019': '벚꽃 정원 (가칭)', 'st101': '그랜드 아레나', 'st102': '선샤인 아레나 · 낮', 'st103': '선샤인 아레나 · 노을', 'st104': '선샤인 아레나 · 밤', 'st105': '내추럴 카페', 'st106': '트와일라이트 시티', 'st107': '록 파이어', 'st108': '나카미세 상점가', 'st109': '고도 정원', 'st110': '트로피컬 리조트', 'st111': '라이브 오브 나이트 록', 'st112': '별밤 언덕길 (가칭)'}
def installation_summary(info, receipt, control_count):
    return f"65곡 · 무대 30개 · 자료 {revision(info)[:12]} · 제어 파일 {control_count}개 복구"


_ADD_CHARTS = ('채보 파일이 없습니다. 곡과 무대만 설치했습니다. 다시 업데이트하거나 '
               '이 화면의 ‘파일 추가’에서 sifac-charts.zip을 선택한 뒤 다시 실행하거나 '
               '‘SIFAC 변환 채보 설치’에서 채보만 추가하세요.')


def chart_files(root):
    # Only trust the private Add files folder. Other installers share it.
    import re
    from adminui.tools.installers import ANDROID_UPLOADS
    folder = root / ANDROID_UPLOADS
    if not folder.is_dir() or folder.is_symlink():
        return []
    found = []
    for path in folder.iterdir():
        # Add files appends a random suffix when an earlier ZIP is still present.
        if (re.fullmatch(r'sifac-charts(?:-[a-f0-9]{32})?\.zip', path.name, re.I)
                and not path.is_symlink() and path.is_file()):
            found.append((path.stat().st_mtime_ns, path))
    return [path for _, path in sorted(found, reverse=True)]


def chart_options(query):
    files = chart_files(_root().resolve())
    return [dict(value='auto', label='자동 · ' + (files[0].name if files else '채보도 함께 받기')),
            dict(value='off', label='이번에는 곡과 무대만 설치')]


def prepare_charts(root, selection, job):
    """Fetch only before stopping the server. An explicit local choice wins."""
    if isinstance(selection, list) and len(selection) == 1:
        selection = selection[0]
    if selection not in ("auto", "", None) or chart_files(root):
        return None
    import archive_profile_download as archive
    import sifac_charts
    try:
        job.log("SIFAC 채보 확인 중 · 초급·중급·상급")
        return sifac_charts.fetch_charts(root, job, archive.public_http)
    except archive.Cancelled:
        raise
    except (ValueError, OSError, archive.DownloadError) as error:
        job.log("채보를 받지 못했습니다 · " + type(error).__name__)
        return None


def install_local_charts(root, selection, automatic=None):
    import sifac_charts
    if isinstance(selection, list):
        need(len(selection) == 1, 'sifac-charts.zip 하나를 선택하세요.')
        selection = selection[0]
    if selection == 'off':
        return '이번에는 채보를 변경하지 않았습니다.'
    files = chart_files(root)
    if selection not in ('auto', '', None):
        files = [p for p in files if p.name == selection]
    elif not files and automatic is not None:
        if automatic == sifac_charts.cached_charts(root):
            files = [automatic]
    if not files:
        return _ADD_CHARTS
    try:
        result = sifac_charts.install(root, files[0], regions=['gl'])['regions']['gl']
    except Exception as exc:
        if sifac_charts.pending(root):
            raise
        return ('곡과 무대 설치 완료 · 채보 설치 실패 · ' + str(exc) +
                '\n파일을 확인하고 ‘SIFAC 변환 채보 설치’에서 다시 시도하세요.')
    return (f"채보 초급·중급·상급 · {len(result['installed'])}곡 설치 · "
            f"{len(result['unchanged'])}곡 유지 · ZIP에 없는 곡 {len(result['absent'])}곡")


def run(job,params):
    from database_maintenance import guard
    from mv_song_remove import _require_server_stopped
    info=metadata()
    root=_root().resolve()
    change=params.get('song')
    repair=params.get('_repair') is True
    import sifac_charts
    # A file can be between its live and saved locations after a crash.
    # Unlike a read-only menu refresh, an update must not ignore a busy guard.
    if job.should_stop():return 'Cancelled'
    with guard(root):
        sifac_charts.recover(root)
    if not change:
        db,_=connect(root)
        with closing(db):
            old=previous(db,info,repair=repair)
            if repair:
                need(old,'SIFAC 설치 기록이 없습니다. 먼저 설치 또는 업데이트를 사용하세요.')
                from adminui.tools.sifac_units import missing_ids
                missing=missing_ids(db,old)
                job.log('등록 복구 대상 · '+(', '.join('%04d'%(x-93000) for x in sorted(missing)) or '없음')+' · 기존 파일 검사 중')
        if job.should_stop():return 'Cancelled'
        job.log('APK 내 SIFAC 제어 자료 확인 중')
        from adminui.tools.sifac_android_data import provision
        try:
            count=provision(root,full=True)
            need(hashlib.sha256((root/'sifac-runtime/client.idx').read_bytes()).hexdigest()==info['controls'],'client.idx SHA-256 mismatch')
        except Exception as exc:
            raise RuntimeError(f'APK 내 SIFAC 제어 자료 복구 실패 · {type(exc).__name__} · {exc}') from exc
        if count:job.log(f'APK에서 제어 자료 {count}개 복구 완료')
        if job.should_stop():return 'Cancelled'
        pending=prepare(root,info,job,old)
        automatic = None
        if not repair:
            import archive_profile_download as archive
            try:
                automatic = prepare_charts(root, params.get("addon"), job)
            except archive.Cancelled:
                return "Cancelled"
        job.log("모든 자료 검증 완료 · 설치 준비 중")
    if job.should_stop():return 'Cancelled'
    with serverctl.installation_server(job.log,stop=True,restart=serverctl._controller is not None),guard(root):
        _require_server_stopped()
        # Downloads happen outside the guard. Never apply a plan across an unfinished move.
        need(not sifac_charts.pending(root), sifac_charts.UNFINISHED)
        if job.should_stop():return 'Cancelled'
        if change:
            live,number=int(change),int(params['stage'])
            if 'slots' not in params and 'previous_slots' not in params:
                choose(root,info,live,number)
                return 'SIFAC %04d → st%03d'%(live-93000,number)
            def parse(key):
                values=str(params.get(key,'')).split(',')
                need(len(values)==3 and all(v.isascii() and v.isdecimal() and len(v)<=3 for v in values),
                     '세 무대의 선택을 확인하세요.')
                return tuple(map(int,values))
            slots=parse('slots')
            choose_slots(root,info,live,slots,parse('previous_slots'))
            return 'SIFAC %04d · '%(live-93000)+' · '.join('%s st%03d'%(name,n) for name,n in zip(_SLOT_NAMES,slots))
        job.log("곡과 무대를 등록하고 있습니다.")
        receipt={}
        apply(root,info,pending,receipt,repair=repair)
        job.log("설치 완료 · 65곡 / 무대 30개")
        charts = ''
        if not repair:
            charts = install_local_charts(root, params.get('addon'), automatic)
            job.log(charts)
    try:
        report=installation_summary(info,receipt,count)
        if repair and missing:
            return '곡 등록 복구 완료 · '+', '.join('%04d'%(x-93000) for x in sorted(missing))+'\n'+report
        return report + (("\n" + charts) if charts else "")
    except Exception as exc:
        job.log('설치 내역 표시 오류 · '+type(exc).__name__)
        return '설치 완료 · 변경 내역을 읽을 수 없습니다.'

def tools():
    data=metadata()
    cols,rows=data['tables']['masterdata.db']['_elichika_mv_studio_song']
    tracks=groups(data)
    choices=[dict(value=str(row[cols.index('live_id')]),label=row[cols.index('title')]) for row in rows]
    choices.sort(key=lambda x:int(x['value']))
    for item in choices:item['label']+=' · '+('Aqours' if tracks[int(item['value'])]>=100 else 'μ’s')
    stages=[dict(value=str(x),label=_STAGE_NAMES['st%03d'%x]) for x in stage_numbers(data)]
    def select(job,params):
        need(params.get('song') and params.get('previous_slots'), '무대 설정을 먼저 불러오세요.')
        values = [str(params.get(k, '')) for k in ('hall', 'outdoor', 'special')]
        need(all(v.isascii() and v.isdecimal() and len(v) <= 3 for v in values), '무대를 선택하세요.')
        return run(job, dict(params, stage=values[0], slots=','.join(values)))
    return [
        dict(id='sifac_common_install',label='SIFAC · 65곡 / 무대 30개',description='GL Android · Archive.org · 최초 2.70 GB · 이후 변경된 곡과 무대만 받습니다.',
             run=lambda job, params: run(job, {'_repair': params.get('_repair') is True, 'addon': params.get('addon')}),
             run_label='설치 또는 업데이트', options=chart_options, fields=[
                 dict(name='addon', label='채보 · 초급·중급·상급', type='dynamic_select',
                      file_add=dict(extensions=['zip'], max_files=1, max_bytes=512 * 1024 * 1024,
                                    max_total_bytes=512 * 1024 * 1024),
                      help='설치·업데이트 때 초급·중급·상급을 자동으로 받습니다. 직접 추가한 sifac-charts.zip이 있으면 먼저 사용합니다. '
                           '받지 못하면 곡과 무대만 설치합니다. 채보만 설치하거나 제거할 때는 변환 채보 도구를 이용하세요.')]),
        dict(id='sifac_common_stage',label='SIFAC · MV / MP4 무대 선택',description='μ’s · 001–019 (−010) / Aqours · 101–112',
             run=select,options=stage_options,run_label='Apply',fields=[
                 dict(name='song',label='Song',type='select',options=choices,default=choices[0]['value']),
                 *[dict(name=key, label=label, type='select', options=stages)
                   for key, label in zip(('hall', 'outdoor', 'special'), _SLOT_NAMES)]])]
