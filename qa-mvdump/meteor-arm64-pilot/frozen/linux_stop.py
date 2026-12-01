"""Bounded Linux external pause/read transport for one caller-selected owned thread."""

from ctypes import CDLL, Structure, addressof, byref, c_int, c_long, c_size_t, c_void_p, create_string_buffer, get_errno
from dataclasses import dataclass
import errno
import os
from pathlib import Path
import signal
from struct import unpack_from
from time import monotonic, sleep


PTRACE_CONT = 7
PTRACE_DETACH = 17
PTRACE_GETSIGINFO = 0x4202
PTRACE_GETREGSET = 0x4204
PTRACE_SETREGSET = 0x4205
PTRACE_SEIZE = 0x4206
PTRACE_INTERRUPT = 0x4207
PTRACE_EVENT_STOP = 128
NT_PRSTATUS = 1
NT_ARM_HW_BREAK = 0x402
TRAP_HWBKPT = 4
WAIT_TRACED_THREADS = 0x40000000
MAX_POINTER = 1 << 48
LIBC = CDLL(None, use_errno=True)
LIBC.ptrace.argtypes = [c_int, c_int, c_void_p, c_void_p]
LIBC.ptrace.restype = c_long

class IOVec(Structure):
    _fields_ = [('base', c_void_p), ('length', c_size_t)]


LIBC.process_vm_readv.argtypes = [c_int, c_void_p, c_long, c_void_p, c_long, c_long]
LIBC.process_vm_readv.restype = c_long


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def invoke(request, tid, address=0, data=0):
    # All callsites use a fixed allowlisted debugger request. No target writes
    # except the ARM kernel hardware-breakpoint regset exposed separately.
    result = LIBC.ptrace(request, tid, address, data)
    if result < 0:
        raise OSError(get_errno(), 'ptrace debugger request failed')
    return result


def proc_bytes(directory, name, maximum):
    with (directory/name).open('rb') as source:
        data=source.read(maximum+1)
    need(0<len(data)<=maximum, 'bounded proc data unavailable')
    return data


def proc_stat(directory, expected):
    data=proc_bytes(directory,'stat',8192)
    start,end=data.find(b'('),data.rfind(b')')
    need(0<start<end and int(data[:start])==expected,'proc stat identity differs')
    tail=data[end+2:].split()
    need(len(tail)>19,'unreadable proc stat start identity')
    return int(tail[19]),tail[0]


def proc_status(directory):
    rows=proc_bytes(directory,'status',32768).splitlines()
    return dict(line.split(b':',1) for line in rows if b':' in line)


@dataclass(frozen=True)
class Identity:
    pid: int
    tid: int
    process_start: int
    worker_start: int
    uid: int
    nspid: tuple
    nstid: tuple
    namespace_inode: int
    argv0: bytes


def identity(pid, tid):
    need(type(pid) is int and type(tid) is int and 1<pid<2**31 and 1<tid<2**31 and pid!=os.getpid(),
         'invalid selected process or worker')
    process=Path('/proc')/str(pid)
    worker=process/'task'/str(tid)
    one,two=proc_status(process),proc_status(worker)
    need(int(one[b'Tgid'])==int(two[b'Tgid'])==pid and int(one[b'Pid'])==pid and int(two[b'Pid'])==tid,
         'worker does not belong to selected process group')
    process_start,_=proc_stat(process,pid)
    worker_start,_=proc_stat(worker,tid)
    uid = int(one[b'Uid'].split()[0])
    need(uid==int(two[b'Uid'].split()[0]) and process_start<=worker_start,'process or worker generation differs')
    namespace=(process/'ns/pid').stat().st_ino
    need(namespace==(worker/'ns/pid').stat().st_ino,'process and worker PID namespaces differ')
    pids=tuple(map(int,one[b'NSpid'].split()))
    tids=tuple(map(int,two[b'NSpid'].split()))
    need(pids and tids and len(pids)==len(tids) and (pids[0],tids[0])==(pid,tid),'unverified PID namespace mapping')
    argv0=proc_bytes(process,'cmdline',16384).split(b'\x00',1)[0]
    return Identity(pid,tid,process_start,worker_start,uid,pids,tids,namespace,argv0)


@dataclass(frozen=True)
class Region:
    first: int
    last: int
    permissions: str
    file_offset: int
    device: str
    inode: int
    path: str


def maps(pid):
    result=[]
    for line in proc_bytes(Path('/proc')/str(pid),'maps',2*1024*1024).decode('utf-8','surrogateescape').splitlines():
        fields=line.split(maxsplit=5)
        need(len(fields) in (5,6),'unknown proc mapping row')
        span,perm,offset,dev,inode=fields[:5]
        first,last=(int(x,16) for x in span.split('-'))
        need(0<first<last and (not result or result[-1].last<=first),'map ranges overlap or are unordered')
        result.append(Region(first,last,perm,int(offset,16),dev,int(inode),fields[5] if len(fields)==6 else ''))
    return result


def get_regset(tid, note, capacity):
    out = create_string_buffer(capacity)
    io = IOVec(addressof(out),capacity)
    invoke(PTRACE_GETREGSET,tid,note,byref(io))
    need(0<io.length<=capacity,'unsupported native regset length')
    return out.raw[:io.length]


def set_arm_break_slot0(tid, data):
    need(isinstance(data,bytes) and len(data)==24,'only fixed ARM hardware debug slot metadata is writable')
    payload=create_string_buffer(data)
    io=IOVec(addressof(payload),len(data))
    invoke(PTRACE_SETREGSET,tid,NT_ARM_HW_BREAK,byref(io))


class SelectedWorker:
    """One chosen TID, zero ptrace options, bounded exact stops and release."""

    def __init__(self, expected, *, event_wait=.35, release_wait=.35):
        need(isinstance(expected,Identity) and .01<=event_wait<=1 and .01<=release_wait<=1,'unsupported pause timeout')
        self.expected=expected
        self.pid,self.tid=expected.pid,expected.tid
        self.event_wait=event_wait
        self.release_wait=release_wait
        self.seized=self.paused=False
        self.signal_to_deliver=0
        self.regions=()
        self.on_detach=None
        self.read_backend=None

    def _check(self):
        need(identity(self.pid,self.tid)==self.expected,'selected process or worker start identity changed')

    def acquire(self):
        self._check()
        worker=Path('/proc')/str(self.pid)/'task'/str(self.tid)
        need(int(proc_status(worker)[b'TracerPid'])==0 and proc_stat(worker,self.tid)[1] not in (b'T',b't',b'Z',b'X'),
             'selected worker already has a tracer or is stopped')
        invoke(PTRACE_SEIZE,self.tid)  # No EXITKILL and no traced siblings or child following.
        self.seized=True
        try:
            self.interrupt(self.event_wait)
            self._check()
            need(self.event==PTRACE_EVENT_STOP and self.stop_signal==signal.SIGTRAP,'unexpected initial worker stop')
            return self
        except BaseException:
            self.close()
            raise

    def _wait(self, timeout):
        deadline=monotonic()+timeout
        while True:
            found,status=os.waitpid(self.tid,os.WNOHANG|WAIT_TRACED_THREADS)
            if found:
                need(found==self.tid,'unexpected stopped thread')
                if not os.WIFSTOPPED(status):
                    self.seized=False
                    raise ValueError('selected worker exited during capture')
                self.stop_signal=os.WSTOPSIG(status)
                self.event=status >> 16
                self.signal_to_deliver=self.stop_signal if self.event==0 else 0
                if self.event==PTRACE_EVENT_STOP and self.stop_signal!=signal.SIGTRAP:
                    self.signal_to_deliver=self.stop_signal
                self.paused=True
                self._check()
                return
            if monotonic()>=deadline:
                raise TimeoutError('bounded native stop timed out')
            sleep(.001)

    def interrupt(self, timeout=None):
        need(self.seized and not self.paused,'interrupt requires one running traced worker')
        self._check()
        invoke(PTRACE_INTERRUPT,self.tid)
        self._wait(self.event_wait if timeout is None else timeout)

    def resume(self):
        need(self.seized and self.paused,'resume requires one paused traced worker')
        self._check()
        invoke(PTRACE_CONT,self.tid,0,self.signal_to_deliver)
        self.paused=False
        self.signal_to_deliver=0
        self.regions=()

    def refresh_maps(self):
        need(self.paused,'maps are read only at a selected paused worker')
        self._check()
        self.regions=maps(self.pid)

    def mapping(self,address):
        need(self.paused,'target mapping is available only at a selected pause')
        return next((r for r in self.regions if r.first<=address<r.last),None)

    def read(self,address,count):
        need(self.paused and type(address) is int and type(count) is int and
             0<address<MAX_POINTER and 0<count<=160 and address+count<=MAX_POINTER,
             'external byte read exceeds selected paused bounds')
        region=self.mapping(address)
        need(region is not None and region.permissions[0]=='r' and address+count<=region.last,'unreadable selected mapping')
        if self.read_backend != 'proc-mem':
            result=create_string_buffer(count)
            local=IOVec(addressof(result),count)
            remote=IOVec(address,count)
            got=LIBC.process_vm_readv(self.tid,byref(local),1,byref(remote),1,0)
            if got == count:
                self.read_backend='process_vm_readv'
                return result.raw[:count]
            error=get_errno() if got<0 else 0
            if error!=errno.ENOSYS:
                if got<0:
                    raise OSError(error,'bounded external process byte read failed')
                raise ValueError('short bounded external process byte read')
            self.read_backend='proc-mem'
        self._check()
        fd=os.open(Path('/proc')/str(self.pid)/'mem',os.O_RDONLY|os.O_CLOEXEC|os.O_NOFOLLOW)
        try:
            data=os.pread(fd,count,address)
        finally:
            os.close(fd)
        need(len(data)==count,'short bounded proc memory read')
        return data

    def hardware_trap(self, address):
        need(self.seized and self.paused and self.event==0 and self.stop_signal==signal.SIGTRAP,
             'stop is not a hardware trap')
        info=create_string_buffer(128)
        invoke(PTRACE_GETSIGINFO,self.tid,0,byref(info))
        signo,_,code=unpack_from('<iii',info.raw)
        fault=unpack_from('<Q',info.raw,16)[0]
        need(signo==signal.SIGTRAP and code==TRAP_HWBKPT and fault==address,'unexpected SIGTRAP origin')
        self.signal_to_deliver=0  # Consume only our verified breakpoint delivery stop.

    def close(self):
        if not self.seized:
            return
        if not self.paused:
            self.interrupt(self.release_wait)
        # Always detach even if exact restoration could not be confirmed. The
        # supervised tracer must then exit and report an incomplete capture.
        try:
            if self.on_detach is not None:
                self.on_detach()
        finally:
            invoke(PTRACE_DETACH,self.tid,0,self.signal_to_deliver)
            self.seized=self.paused=False
            self.regions=()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *_):
        self.close()
