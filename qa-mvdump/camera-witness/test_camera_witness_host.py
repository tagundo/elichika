from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import json

from camera_witness_host import build_dumper

root = Path(__file__).resolve().parent
plan_path = root / 'display01-role-plan.json'


class Base:
    def __init__(self, evidence, target=12022):
        self.evidence = evidence
        self.result = {'target_live': target}
        self.current_agent = object()
        self.c = {'agent': lambda: self.current_agent}
        self.stop_reason = None
        self.cfg = SimpleNamespace(parts_per_interval=0, shot_max=0)
        self.ever_active = True
        self.fail_next = False
        self.calls = []
        self.options = None

    def after_frame(self, raw_time):
        self.last_time = raw_time

    def stop(self, reason):
        self.stop_reason = reason

    def call(self, method, args):
        self.calls.append(method)
        if method == 'mvruntimeorderarmwindow':
            if self.fail_next:
                self.fail_next = False
                raise RuntimeError('synthetic missing clone')
            self.options = args
            return {'eventId': args['eventId']}
        if method == 'mvruntimeorderwindowfinish':
            return {'discovery': {'eventId': self.options['eventId'], 'source': {'loadEpoch': self.options['loadEpoch']}},
                    'captures': []}
        assert method == 'mvruntimeorderwindowcancel'

    def finish(self):
        return 'base-finished'


def main():
    cls = build_dumper(Base, plan_path)
    with TemporaryDirectory(dir=root) as folder:
        out = Path(folder)
        first = cls(out, target=12025)
        first.after_frame(94)
        assert first.calls == []
        tested = cls(out)
        tested.after_frame(88)
        assert tested.calls == []
        tested.fail_next = True
        tested.after_frame(93.0)
        tested.after_frame(93.1)
        assert len(tested.calls) == 1 and tested.camera_errors[0]['phase'] == 'arm'
        tested.after_frame(93.5)
        tested.after_frame(94.0)
        tested.after_frame(95.6)
        assert tested.calls == ['mvruntimeorderarmwindow', 'mvruntimeorderarmwindow', 'mvruntimeorderwindowfinish']
        tested.after_frame(108.0)
        tested.current_agent = object()
        tested.after_frame(108.5)
        assert tested.camera_errors[-1]['phase'] == 'rebind'
        assert tested.camera_inflight['clipOrdinal'] == 3
        tested.after_frame(109.6)
        tested.after_frame(116.5)
        assert tested.finish() == 'base-finished'
        result = json.loads((out / 'camera1-order-1202203.json').read_bytes())
        assert [entry['ordinal'] for entry in result['captures']] == [1, 3, 4]
        for parts, shots, omit_first, expected in (
            (0, 0, False, 'camera-windows-closed'),
            (1, 0, False, None),
            (0, 1, False, None),
            (0, 0, True, None),
        ):
            host = cls(out)
            host.cfg = SimpleNamespace(parts_per_interval=parts, shot_max=shots)
            if not omit_first:
                host.after_frame(93.5)
                host.after_frame(95.6)
            host.after_frame(108.0)
            host.after_frame(109.6)
            host.after_frame(116.5)
            host.after_frame(117.9)
            assert host.stop_reason is None and host.camera_inflight['clipOrdinal'] == 4
            host.after_frame(118.1)
            assert host.stop_reason == expected and host.camera_inflight is None
    print('PASS host clock trigger, no cross-song capture, retry limit, observer rebind, and evidence closure (synthetic)')


if __name__ == '__main__':
    main()
