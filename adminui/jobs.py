"""Job manager bridging tool callbacks to a Server-Sent-Events stream.

Events are buffered in a list so a client connecting slightly late still replays
everything. Android shares this guarded manager with the SIFAS webtools panel;
its callback and completed-output contracts must remain compatible.
"""
import os
from pathlib import Path
import sys
import threading
import time
import traceback
import uuid

from database_maintenance import BusyError, guard
import sifac_runtime_data
from adminui.serverctl import whole_job_server


def _phrase(text, lang):
    """The job manager's own words in the job's language (tools translate their own summaries)."""
    if not lang:
        return text
    try:
        from adminui import i18n
    except ImportError:
        return text
    return i18n.tr(text, lang)


class Job:
    def __init__(self, job_id: str, tool_id: str, lang=None):
        self.id = job_id
        self.tool_id = tool_id
        self.lang = lang
        self.status = "queued"
        self.cancel_event = threading.Event()
        self._cancel_asked = False
        self._events = []
        self._cond = threading.Condition()
        self._done = False
        self._output_paths = []
        self.offers = []  # other ways to run the tool, for the user to choose: {"label", "params"}
        self._t0 = time.monotonic()       # for the [+s] elapsed stamp on log lines

    def emit(self, event: dict):
        with self._cond:
            self._events.append(event)
            if event.get("type") == "done":
                self._done = True
            self._cond.notify_all()

    def elapsed(self):
        return time.monotonic() - self._t0

    def log(self, line):
        # stamp each line with the time since the job started, so a slow stage is
        # obvious from the gap between consecutive log lines.
        self.emit({"type": "log", "line": f"[+{self.elapsed():5.1f}s] {line}"})

    def progress(self, done, total):
        try:
            self.emit({"type": "progress", "done": int(done), "total": int(total)})
        except (TypeError, ValueError):
            pass

    def should_stop(self) -> bool:
        """For the tool, where it can stop. A cancel that no tool asks for any more, because it is changing the
        databases, counts for nothing: the job ends as what it did, and its server starts again."""
        if self._cancel_asked:
            self.cancel_event.set()
        return self.cancel_event.is_set()

    def add_output(self, path):
        """Match the modtools job contract used by the Android shared manager.

        Publish completed files only. Android deliberately uses this guarded
        manager for both panels, including the viewer's model/recipe exports.
        """
        path = Path(path).resolve()
        if not path.is_file() or path.stat().st_size == 0:
            return
        with self._cond:
            value = str(path)
            if value not in self._output_paths:
                self._output_paths.append(value)

    def output_paths(self):
        with self._cond:
            return list(self._output_paths)

    def event_at(self, index: int, timeout: float):
        with self._cond:
            while index >= len(self._events):
                if self._done:
                    return None
                if not self._cond.wait(timeout=timeout):
                    return None
            return self._events[index]

    @property
    def event_count(self) -> int:
        with self._cond:
            return len(self._events)

    @property
    def is_done(self) -> bool:
        return self._done


class JobManager:
    def __init__(self, root=None):
        self._jobs = {}
        self._lock = threading.Lock()
        self._active = 0
        self.sync_stage_cues = None
        # Bind once when the panel is imported after launcher chdir. A tool's
        # temporary cwd change must not select a different maintenance lock.
        self._runtime_root = os.path.realpath(os.path.abspath(root if root is not None else os.getcwd()))

    def bind_runtime_root(self, root):
        """Bind an imported manager before serving; never redirect active jobs."""
        runtime_root = os.path.realpath(os.path.abspath(root))
        with self._lock:
            if runtime_root == self._runtime_root:
                return
            if self._active or any(not job.is_done for job in self._jobs.values()):
                raise BusyError()
            self._runtime_root = runtime_root

    def create(self, tool_id: str, lang=None) -> Job:
        job_id = uuid.uuid4().hex[:12]
        job = Job(job_id, tool_id, lang)
        with self._lock:
            self._jobs[job_id] = job
        return job

    def get(self, job_id: str):
        with self._lock:
            return self._jobs.get(job_id)

    def cancel(self, job_id: str) -> bool:
        job = self.get(job_id)
        if job:
            job._cancel_asked = True
            return True
        return False

    def run_async(self, job: Job, fn):
        with self._lock:
            runtime_root = self._runtime_root
            self._active += 1

        def server_log(line):
            words = line.strip()  # serverctl indents its lines
            job.log(line.replace(words, _phrase(words, job.lang)) if words else line)

        def runner():
            try:
                # Include all tool code, even stop_server=False paths, and its
                # context-manager exit/restart request. The outer Java hold
                # defers actual startup until the DB guard has been released.
                with whole_job_server(server_log) as lifecycle:
                    with guard(runtime_root):
                        job.status = "running"
                        summary = str(fn(job) or "")
                        if self.sync_stage_cues and not job.cancel_event.is_set():
                            # On NAS, publish against the same DB snapshot before the pending restart.
                            self.sync_stage_cues(job.log, full=job.tool_id == "repair_sifac")
                        lifecycle.successful = not job.cancel_event.is_set()
                # Java finish/restart runs after the DB guard is released, so
                # another preparation thread can take its nonblocking lease.
                if lifecycle.restart_pending:
                    summary += _phrase("; server restarted" if lifecycle.restarted else "; server restart cancelled",
                                       job.lang)
                if not self.sync_stage_cues:
                    sifac_runtime_data.refresh(runtime_root, job.log)
                took = _phrase("(took {seconds}s)", job.lang).replace("{seconds}", f"{job.elapsed():.1f}")
                summary = f"{summary} {took}".strip() if summary else took
                if job.cancel_event.is_set():
                    job.status = "cancelled"
                    job.emit({"type": "done", "status": "cancelled", "summary": summary,
                              "output_paths": job.output_paths()})
                else:
                    job.status = "done"
                    job.emit({"type": "done", "status": "done", "summary": summary, "offers": job.offers,
                              "output_paths": job.output_paths()})
            except BusyError as error:
                job.status = "error"
                job.emit({"type": "log", "line": str(error)})
                job.emit({"type": "done", "status": "error", "summary": str(error),
                          "reason": error.reason, "retryable": True,
                          "output_paths": job.output_paths()})
            except Exception as exc:  # noqa: BLE001
                job.status = "error"
                consent = getattr(exc, "consent", None)
                if isinstance(consent, dict):
                    # Nothing was done: the tool needs the user's explicit choice (e.g. installing an MV
                    # timeline pack whose values could not be checked). The panel asks with ``consent``
                    # and runs the job again with consent["param"] set to true. The message is the
                    # summary only: the panel prints the summary at the end of the console.
                    job.emit({"type": "done", "status": "error", "summary": str(exc), "code": consent.get("code"),
                              "consent": consent, "output_paths": job.output_paths()})
                    return
                # One plain line, then the message. The traceback always goes to the server's own log
                # (to send when asking for help); the job console gets it only for an unexpected error,
                # marked "detail" so that a panel can keep it folded away. ValueError and RuntimeError
                # themselves (not their subclasses) are what the tools raise with a message for the user.
                detail = traceback.format_exc()
                try:
                    sys.stderr.write(f"[job {job.tool_id}] {detail}")
                    sys.stderr.flush()
                except Exception:  # noqa: BLE001 - a closed log must not hide the error from the user
                    pass
                job.emit({"type": "log", "line": _phrase("This did not finish. The reason is on the next line.", job.lang)})
                job.emit({"type": "log", "line": f"ERROR: {exc}"})
                if type(exc) not in (ValueError, RuntimeError):
                    lead = _phrase("Technical details (send these when you ask for help):", job.lang)
                    job.emit({"type": "log", "line": f"{lead}\n{detail}", "detail": True})
                job.emit({"type": "done", "status": "error", "summary": str(exc),
                          "output_paths": job.output_paths()})
            finally:
                with self._lock:
                    self._active -= 1

        thread = threading.Thread(target=runner, name=f"job-{job.id}", daemon=True)
        try:
            thread.start()
        except BaseException:
            with self._lock:
                self._active -= 1
            raise
        return thread


MANAGER = JobManager()


# Signed SIFAC data channel. No executable downloads, archive extraction or DB writes here.
import base64, hashlib, json, re, tempfile, zlib, zipfile, shutil
from urllib.error import HTTPError
_DATA_KEY = 0xDD0C210EC855840B5CBDF4E52B4DFFF2F99170650C5BDD1D33FA67B445EBA72C71696A9AD400C5DC677D10F7EDD17EF969D949350463637509CD364C024BA09F90F0078BFAD85D3794DA7AD492A8315EC3907B8B597D7220D76841F33A85D7E771EBDF7E7600003EAF2532C531D40E6E8909528FE03E4AD5E9DFE0DB0D003FFAD83EF75B4F9D4657F99C854D55D9A9ED6B63D8AA64D87F3C80529C0C6EBE1234E87D8EEED701A9B86E6D3CDBE2557881AFF8799F36C4D209C5CECD3AB7025F77DDB3747CD93E6F99962E34C787D7375584F1197A5CAD4B95BB22C3ED5480D33DA23A1B517BBBD2F3834D5440A33E7836C0651E5563AF3DC13C0828F24C9B348550A798E56FC06D0D5C12F8EEB61D1D0401F7935C61D8D2A46E196A6E37191020A7F0A871A01C23192CFDB775C0AC1D4329F3A05474DB0A29EC18F3EDD3A0335BD0AF8844FF1BB68454CDB25631E3E936780484D7202EF7BDD1C00C586CAC3B005ED50A05F12DB630128AA5EE18D1A1F2A34889E1686E32013F6F6ACF3119660F
_PLATFORM = "apple"
_CHANNEL = 'https://archive.org/download/elichika-sifac-songs/'
def _require(test):
    if not test:
        raise ValueError("Invalid SIFAC update")

def _verified(envelope):
    msg = base64.b64decode(envelope['message'], validate=True)
    signature = base64.b64decode(envelope['signature'], validate=True)
    x = int.from_bytes(signature,'big')
    _require(len(signature)==384 and x < _DATA_KEY)
    # RFC 8017 RSASSA-PKCS1-v1_5 with exactly SHA256 / RSA-3072.
    digest = bytes.fromhex('3031300d060960864801650304020105000420') + hashlib.sha256(msg).digest()
    _require(pow(x,65537,_DATA_KEY).to_bytes(384,'big') == b'\x00\x01' + b'\xff'*330 + b'\x00' + digest)
    data = json.loads(msg)
    _require(data['channel']=='elichika-sifac-v1' and type(data['version']) is int and 1<=data['version']<2**53)
    row = data[_PLATFORM]
    _require(re.fullmatch('[a-f0-9]{64}',row['sha256']) and 0<row['bytes']<=384*1024**2)
    _require(all(type(data[k]) is int and data[k]>0 for k in ('songs','stages','minApp','minGame','schema')))
    return data

def _read_url(name, limit):
    from archive_profile_download import PublicHTTP
    with PublicHTTP().open(_CHANNEL+name) as f:
        data=f.read(limit+1)
        _require(len(data)<=limit)
        return data

def _validate(info, desc, songs, stages):
    _require(info['schema']==1 and len(songs)==desc['songs'] and len(stages)==desc['stages'])
    units={u['code']:u for u in info['units']}
    _require(len(units)==len(info['units'])==len(songs)+len(stages))
    for code,u in units.items():
        _require(u['kind'] in ('songs','stages') and re.fullmatch(r'[01][0-9]{3}' if u['kind']=='songs' else r'st[0-9]{3}',code))
        _require(re.fullmatch(r'[A-Za-z0-9_.-]+\.(?:zip|bin)',u['file']) and re.fullmatch('[0-9a-f]{64}',u['sha256']) and u['size']>0)
        _require(code in (songs if u['kind']=='songs' else stages))
        for member in u['members']:
            _require(member in info['files'] and member.startswith(('assets/stages/','static/')) and '..' not in member and '\\' not in member)
    cols,rows=info['tables']['masterdata.db']['m_live_3d_asset']
    _require({r[cols.index('id')] for r in rows}=={(93000+int(c))*100+i for c in songs for i in (1,2,3)})
    _require(all('st%03d'%(r[cols.index('live_stage_master_id')]-1900000000) in stages for r in rows))

# Catalog capabilities shipped with the tools. Independent of the host's
# release tag and of the game version required to play a particular pack.
_SIFAC_CATALOG_APP = 2027010104
_SIFAC_CATALOG_GAME = 2026122426


def _compatible(d):
    return (d['schema'] == 1 and d['minApp'] <= _SIFAC_CATALOG_APP
            and d['minGame'] <= _SIFAC_CATALOG_GAME)

def _load_set(path,desc,full=False):
    meta=desc[_PLATFORM]
    _require(_compatible(desc) and path.is_file() and not path.is_symlink() and path.stat().st_size==meta['bytes'])
    with path.open("rb") as stream:_require(hashlib.file_digest(stream,"sha256").hexdigest()==meta["sha256"])
    if _PLATFORM=='android':
        from adminui.tools.sifac_android_data import package_data
        old=package_data()
        obj=json.loads(path.read_bytes())
        def unpack(d,k):
            z=zlib.decompressobj()
            b=z.decompress(base64.b64decode(d[k],validate=True),32*1024**2)
            _require(z.eof and not z.unused_data)
            return json.loads(b)
        info=unpack(obj,'catalog')
        _require(obj['controls']==old['controls'] and obj['count']==old['count'] and info['controls']==unpack(old,'catalog')['controls'])
        _require(obj['neutral']==old['neutral'])
        _validate(info,desc,unpack(obj,'gaze'),obj['stages'])
        return obj,info
    import sifac_catalog as sc
    with zipfile.ZipFile(path) as z:
        _require(sum(i.file_size for i in z.infolist())<=512*1024**2 and len(z.namelist())==len(set(z.namelist())))
        if full:_require(z.testzip() is None)
    kit=sc.Kit(path, verified_archive=meta['sha256'])
    for k in kit.index['files'] if full else ():
        kit.read(k)
    _validate(kit.catalog.info,desc,kit.index['timelines'],kit.index['stages'])
    return kit,kit.catalog.info

def _codes(info):
    return {u['code'] for u in info['units']}

class SifacUpdates:
    def __init__(self):
        self.lock=threading.RLock()
        self.root=self.active=self.busy=None
        self.error=''
        self.data={}
    def _save(self,**changes):
        d={**self.data,**changes}
        self.root.mkdir(mode=0o700,exist_ok=True)
        _require(self.root.resolve()==self.root)
        with tempfile.NamedTemporaryFile(dir=self.root,delete=False) as f:
            f.write(json.dumps(d).encode());f.flush();os.fsync(f.fileno())
        os.replace(f.name,self.root/'state.json')
        self.data=d
    def bind(self):
        with self.lock:
            root=Path(MANAGER._runtime_root).resolve()/'.sifac-updates-v1'
            if self.root==root:return
            self.root=root
            self.data={}
            self.error=''
            self.active=None
            try:
                _require(root.resolve()==root)
                path=root/'state.json'
                if not path.exists():return
                _require(path.stat().st_size<=512*1024)
                d=json.loads(path.read_bytes())
                if d.get('offer'):_verified(d['offer'])
                self.data=d
                self.error=d.get("lastError","")
                if d.get('current'):
                    a=_verified(d['current'])
                    self.active=_load_set(root/a[_PLATFORM]['sha256'],a)
            except Exception:
                self.error='invalid'
    def current(self):
        self.bind()
        return self.active
    def _run(self,action,root,offer):
        error=''
        try:
            if action=='check':
                e=json.loads(_read_url('sifac-updates-v1.json',65536))
                a=_verified(e)
                with self.lock:
                    _require(self.root==root)
                    for prior in (offer,self.data.get('current')):
                        if prior:
                            b=_verified(prior)
                            _require(a['version']>b['version'] or a==b)
                    self._save(offer=e,checked=int(time.time()),lastError='')
            else:
                a=_verified(offer)
                m=a[_PLATFORM]
                _require(_compatible(a))
                if shutil.disk_usage(root).free<m['bytes']+16*1024**2:raise OSError(28,'space')
                target=root/m['sha256']
                with tempfile.TemporaryDirectory(dir=root) as tmp:
                    f=Path(tmp)/'data'
                    _download(m,f)
                    candidate,info=_load_set(f,a,True)
                    if self.active:base=self.active[1]
                    elif _PLATFORM=='android':
                        from adminui.tools.sifac_common import metadata
                        base=metadata()
                    else:
                        from adminui.tools.sifac import _kit
                        base=_kit(root.parent).catalog.info
                    _require(_codes(base)<=_codes(info))
                    with self.lock,MANAGER._lock:
                        _require(root==self.root and self.data.get('offer')==offer)
                        if MANAGER._active:raise BlockingIOError()
                        os.replace(f,target)
                        if _PLATFORM=='apple':candidate.path=target
                        self._save(current=offer)
                        self.active=candidate,info
        except HTTPError as ex:error='empty' if ex.code==404 else 'offline'
        except BlockingIOError:error='busy'
        except OSError as ex:error='space' if ex.errno==28 else 'offline'
        except Exception:error='invalid'
        finally:
            with self.lock:
                if root==self.root:
                    self.error=error
                    if action=='check' and error:
                        try:self._save(lastError=error)
                        except OSError:pass
                self.busy=None
    def status(self,action=''):
        self.bind()
        with self.lock:
            now=int(time.time())
            if action in ('on','off'):self._save(auto=action=='on')
            last=self.data.get('attempt',0)
            auto=self.data.get('auto',True)
            e=self.data.get('offer')
            d=_verified(e) if e else {}
            current=_verified(self.data['current'])['version'] if self.active else 0
            new=d.get('version',0)>current
            ready=new and _compatible(d)
            if action in ('','on') and auto and not 0<=now-last<86400:action='check'
            if not self.busy and (action=='check' or (action=='fetch' and ready)):
                if action=='check':self._save(attempt=now)
                self.busy=action
                self.error=''
                threading.Thread(target=self._run,args=(action,self.root,e),daemon=True).start()
            return dict(auto=auto,active=current,checked=self.data.get('checked',0),
                status=self.busy or self.error or ('new' if ready else 'upgrade' if new else 'ok' if d else 'idle'),
                offer=d.get('version'),ready=ready,busy=bool(self.busy),songs=d.get('songs'),stages=d.get('stages'),
                size=d.get(_PLATFORM,{}).get('bytes'),platform=_PLATFORM)

sifac_updates=SifacUpdates()

def _download(m,f):
    from archive_profile_download import PublicHTTP
    name='sifac-'+m['sha256']+('.json' if _PLATFORM=='android' else '.zip')
    with PublicHTTP().open(_CHANNEL+name) as src,f.open('xb') as dst:
        remaining=m['bytes']
        while remaining:
            b=src.read(min(remaining,262144))
            _require(b)
            dst.write(b)
            remaining-=len(b)
        _require(not src.read(1))
        dst.flush()
        os.fsync(dst.fileno())
