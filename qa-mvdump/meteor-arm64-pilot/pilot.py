"""Owned-process ARM64 hardware breakpoint capability pilot."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import resource
from select import select
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'frozen'))
from linux_stop import NT_ARM_HW_BREAK, NT_PRSTATUS, SelectedWorker, get_regset, identity, need, proc_status
from meteor_arm64 import ARM_DEBUG_BYTES, ARM_GPR_BYTES, ArmSlot0, arm_gprs, arm_slots

OPT_IN = 'ELICHIKA_OWN_ARM64_TRACE_PILOT'
TIMEOUT = .65


def exact_line(fd, seconds=TIMEOUT):
    ready, _, _ = select([fd], [], [], seconds)
    if not ready:
        raise TimeoutError('owned fixture pipe deadline')
    data = os.read(fd, 512)
    if not data:
        raise EOFError('owned fixture pipe closed')
    need(data.endswith(b'\n') and data.count(b'\n') == 1, 'unexpected fixture pipe record')
    return data[:-1].split()


def process_ended(proc):
    code = proc.poll()
    if code is not None:
        return 'child-sigtrap' if code == -signal.SIGTRAP else 'child-ended'
    return None


class Toy:
    def __init__(self, proc, binary):
        self.proc, self.binary = proc, binary
        hello = self.receive()
        need(len(hello) == 10 and hello[0] == b'toy', 'fixture anchor hello malformed')
        tid = int(hello[1])
        self.worker = identity(proc.pid, tid)
        self.anchors = tuple(int(word, 16) for word in hello[2:])
        need(tid != proc.pid and self.worker.argv0 == os.fsencode(binary) and
             len(set(self.anchors)) == 8 and all(0 < pc < 1 << 48 and pc % 4 == 0 for pc in self.anchors),
             'fixture anchor or thread identity differs')

    def receive(self):
        return exact_line(self.proc.stdout.fileno())

    def command(self, command):
        self.proc.stdin.write(command + b'\n')
        self.proc.stdin.flush()
        return self.receive()

    def go(self, expected):
        need(self.command(b'go') == [b'scheduled', str(expected).encode()], 'own child schedule differs')

    def state(self):
        result = self.command(b'state')
        need(len(result) == 3 and result[0] == b'state', 'own child state malformed')
        return int(result[1]), int(result[2])

    def until(self, expected):
        deadline = monotonic() + TIMEOUT
        while monotonic() < deadline:
            observed = self.state()
            if observed == (expected, expected * 16 + 8):
                return
            need(observed[0] < expected, 'owned fixture completed out of order')
            sleep(.002)
        raise TimeoutError('owned fixture progress deadline')

    def prove_code(self, worker):
        worker.refresh_maps()
        status = self.binary.stat()
        device = os.major(status.st_dev), os.minor(status.st_dev)
        with self.binary.open('rb') as stub:
            for pc in self.anchors:
                row = worker.mapping(pc)
                need(row is not None and row.permissions.startswith('r-x') and str(self.binary) == row.path and
                     row.inode == status.st_ino and tuple(int(value, 16) for value in row.device.split(':')) == device,
                     'own executable anchor mapping differs')
                stub.seek(row.file_offset + pc - row.first)
                need(worker.read(pc, 4) == stub.read(4), 'live toy anchor differs from freshly compiled executable')


@contextmanager
def run_toy(binary):
    with subprocess.Popen([binary], cwd=HERE, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, bufsize=0) as proc:
        try:
            toy = Toy(proc, binary)
            yield toy
        finally:
            if proc.poll() is None:
                try:
                    proc.stdin.write(b'end\n')
                    proc.stdin.flush()
                    proc.wait(timeout=TIMEOUT)
                except (BrokenPipeError, subprocess.TimeoutExpired):
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait(timeout=TIMEOUT)


def fresh_slot(own):
    with SelectedWorker(own.worker, event_wait=.3, release_wait=.2) as post:
        rows = arm_slots(get_regset(post.tid, NT_ARM_HW_BREAK, ARM_DEBUG_BYTES))
        return not any(address or ctrl & 1 for address, ctrl, _ in rows)


def normal(binary, hardware):
    with run_toy(binary) as own:
        with SelectedWorker(own.worker, event_wait=.3, release_wait=.2) as thread:
            own.prove_code(thread)
            need(own.state() == (0, 0), 'owned fixture did not start idle')
            if hardware:
                slot = ArmSlot0(thread.tid)
                thread.on_detach = slot.restore
                deadline = monotonic() + 1.8
                for index, pc in enumerate(own.anchors):
                    slot.arm(pc)
                    if index == 0:
                        own.go(1)
                    thread.resume()
                    remaining = deadline - monotonic()
                    need(remaining > 0, 'owned breakpoint sequence deadline')
                    thread._wait(min(.3, remaining))
                    thread.hardware_trap(pc)
                    regs = arm_gprs(get_regset(thread.tid, NT_PRSTATUS, ARM_GPR_BYTES))
                    need(regs['pc'] == pc and regs['sp'] > 0, 'owned exact ARM64 trap PC or stack differs')
                    need(own.state() == (0, 16 + index if index else 0),
                         'owned hardware trap is after its exact anchor store')
            else:
                need(len(get_regset(thread.tid, NT_PRSTATUS, 216)) == 216, 'portable x86 core regset unavailable')
                own.go(1)
                need(own.state() == (0, 0), 'only selected worker must remain paused')
        own.until(1)
        own.go(2)
        own.until(2)
        need(identity(own.worker.pid, own.worker.tid) == own.worker, 'worker identity changed across normal release')
        return {'success': True, 'ownedTextMatches': True, 'roundsCompleted': 2, 'exactHardwareStops': 8 if hardware else 0,
                'freshNoActiveSlot': fresh_slot(own) if hardware else None}


def reap_tracer(tracer, seconds=TIMEOUT):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        got, status = os.waitpid(tracer, os.WNOHANG)
        if got:
            return status
        sleep(.002)
    raise TimeoutError('owned tracer did not exit by the deadline')


def start_tracer(own, phase):
    permit_read, permit_write = os.pipe()
    ready_read, ready_write = os.pipe()
    tracer = os.fork()
    if tracer != 0:
        os.close(permit_read)
        os.close(ready_write)
        return tracer, permit_write, ready_read
    os.close(permit_write)
    os.close(ready_read)
    try:
        need(exact_line(permit_read) == [b'trace'], 'owned parent did not grant fixture permission')
        with SelectedWorker(own.worker, event_wait=.3, release_wait=.2) as thread:
            own.prove_code(thread)
            if phase != 'plain-stop':
                slot = ArmSlot0(thread.tid)
                thread.on_detach = slot.restore
                pc = own.anchors[0]
                slot.arm(pc)
                if phase == 'trapped':
                    own.go(1)
                    thread.resume()
                    thread._wait(.3)
                    thread.hardware_trap(pc)
                    regs = arm_gprs(get_regset(thread.tid, NT_PRSTATUS, ARM_GPR_BYTES))
                    need(regs['pc'] == pc and own.state() == (0, 0), 'owned abandonment precondition failed')
            os.write(ready_write, b'ready\n')
            sleep(2)  # Supervisor must end this tracer before scoped self-cleanup.
    except (OSError, ValueError, TimeoutError, EOFError):
        os.write(ready_write, b'unavailable\n')
        os._exit(2)
    os._exit(3)


def default_ptrace_policy():
    scope = Path('/proc/sys/kernel/yama/ptrace_scope')
    try:
        return scope.read_bytes().strip() == b'0'
    except FileNotFoundError:
        return True


def abandoned(binary, phase):
    with run_toy(binary) as own:
        tracer, permit, marker = start_tracer(own, phase)
        admitted = False
        try:
            permission = own.command(f'permit {tracer}'.encode())
            if not (permission == [b'permitted'] or
                    (permission == [b'no-ptracer-policy'] and default_ptrace_policy())):
                return {'outcome': 'one-toy-ptracer-permission-unavailable'}
            os.write(permit, b'trace\n')
            admitted = exact_line(marker) == [b'ready']
        except (OSError, ValueError, TimeoutError, EOFError):
            admitted = False
        finally:
            os.close(permit)
            os.close(marker)
            try:
                os.kill(tracer, signal.SIGKILL)
            except ProcessLookupError:
                pass
            reaped = reap_tracer(tracer)
        if not admitted:
            return {'outcome': 'owned-tracer-precondition-unavailable'}
        need(os.WIFSIGNALED(reaped) and os.WTERMSIG(reaped) == signal.SIGKILL, 'tracer was not force-exited')
        try:
            if phase != 'trapped':
                own.go(1)
            own.until(1)
            own.go(2)
            own.until(2)
            status = proc_status(Path('/proc') / str(own.worker.pid) / 'task' / str(own.worker.tid))
            need(int(status[b'TracerPid']) == 0 and identity(own.worker.pid, own.worker.tid) == own.worker,
                 'owned task identity or tracer status differs after force-exit')
        except (BrokenPipeError, OSError, ValueError, TimeoutError, EOFError):
            return {'outcome': process_ended(own.proc) or 'progress-or-release-unavailable'}
        if phase != 'plain-stop':
            try:
                if not fresh_slot(own):
                    return {'outcome': 'stale-execution-slot'}
            except (OSError, ValueError, TimeoutError):
                return {'outcome': 'fresh-reattach-slot-unavailable'}
        return {'outcome': 'released-two-rounds', 'freshNoActiveSlot': True if phase != 'plain-stop' else None}


def main():
    hardware = len(sys.argv) == 2 and sys.argv[1] == '--arm64'
    portable = len(sys.argv) == 2 and sys.argv[1] == '--portable'
    machine = os.uname().machine
    need(os.uname().sysname == 'Linux' and
         ((hardware and machine == 'aarch64' and os.environ.get(OPT_IN) == '1') or
          (portable and machine == 'x86_64')), 'use explicit owned ARM64 opt-in or the owned x86_64 portable test')
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    with TemporaryDirectory(prefix='owned-bin-', dir=HERE) as directory:
        binary = Path(directory) / 'toy'
        subprocess.run(['/usr/bin/cc', '-std=c11', '-O0', '-fno-inline', '-fno-lto', '-fPIE', '-pie', '-pthread',
                        '-Werror', '-Wall', '-Wextra', str(HERE / 'toy.c'), '-o', binary],
                       check=True, timeout=5, cwd=HERE)
        assert binary.stat().st_size < 128 * 1024
        measured = {'schema': 1, 'scope': 'owned toy pthread', 'architecture': machine,
                    'normal': normal(binary, hardware)}
        for phase in ('armed-before-site', 'trapped') if hardware else ('plain-stop',):
            measured[phase] = abandoned(binary, phase)
        measured['childrenPeakKiB'] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        passed = measured['normal']['success'] and all(
            measured[phase]['outcome'] == 'released-two-rounds'
            for phase in (('armed-before-site', 'trapped') if hardware else ('plain-stop',)))
        if hardware:
            passed = passed and measured['normal']['freshNoActiveSlot']
        print(json.dumps(measured, indent=2))
        return 0 if passed else 1


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, TimeoutError, EOFError, subprocess.SubprocessError) as error:
        print(json.dumps({'schema': 1, 'scope': 'owned toy pthread',
                          'outcome': 'pilot-precondition-or-runtime-unavailable', 'errorClass': type(error).__name__}))
        raise SystemExit(1)
