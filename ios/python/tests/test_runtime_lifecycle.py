import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import elichika_ios_runtime as runtime


class RetryTests(unittest.TestCase):
    def test_go_readiness_grace_requires_recent_verified_work_by_this_generation(self):
        cases = (
            ("cold completion", 116, 125, None, True, 120, None),
            ("warm completion", 10, 38, None, True, None, None),
            ("stalled", None, None, None, True, None, TimeoutError),
            ("repeated old publication", 45, 125, None, True, None, TimeoutError),
            ("publication after deadline", 122, 125, None, True, None, TimeoutError),
            ("overrun after verified work", 116, 151, None, True, 120, TimeoutError),
            ("explicit shorter limit", 116, 125, None, False, None, TimeoutError),
            ("replaced generation", 116, 125, (118, {"generation": 8}), True, None, InterruptedError),
            ("real initialization error", 116, 125, (121, {"phase": "error", "error": "db failure"}),
             True, 120, RuntimeError),
        )
        for name, published_at, ready_at, override, allowed, grace_at, error in cases:
            with self.subTest(name=name):
                now, emitted = [0], []
                def read_status():
                    state = {"generation": 7, "phase": "starting", "ready": ready_at is not None and now[0] >= ready_at,
                             "client_db_publications_verified": published_at is not None and now[0] >= published_at}
                    if override and now[0] >= override[0]:
                        state.update(override[1])
                    return json.dumps(state)
                native = types.SimpleNamespace(go_status=read_status)
                cancel = types.SimpleNamespace(is_set=lambda: False, wait=lambda _: now.__setitem__(0, now[0] + 1))
                with patch.object(runtime, "_native", native), patch.object(runtime, "_cancel", cancel), \
                     patch.object(runtime.time, "monotonic", lambda: now[0]), \
                     patch.object(runtime, "_probe_stage", lambda stage: emitted.append((stage, now[0]))):
                    if error is None:
                        runtime._wait_for_go_ready({"generation": 7}, 120, completion_grace=allowed)
                        self.assertEqual(now[0], ready_at)
                    else:
                        with self.assertRaises(error):
                            runtime._wait_for_go_ready({"generation": 7}, 120, completion_grace=allowed)
                self.assertEqual(emitted, [] if grace_at is None else [("go_verified_clientdb", grace_at)])

    def test_each_go_start_uses_fresh_real_headroom_or_omits_the_hint(self):
        samples = iter((1 << 30, 512 << 20, None, 0, True, -1, 1 << 63))
        started = []
        native = types.SimpleNamespace(available_memory_bytes=lambda: next(samples),
                                       go_start=lambda raw: started.append(json.loads(raw)))
        options = {"region": "gl", "client_db_memory_bytes": 1}
        for _ in range(7):
            runtime.start_go(native, options)
        self.assertEqual(started, [{"region": "gl", "client_db_memory_bytes": 1 << 30},
                                   {"region": "gl", "client_db_memory_bytes": 512 << 20},
                                   *[{"region": "gl"}] * 5])
        self.assertEqual(options["client_db_memory_bytes"], 1)

    def test_the_japanese_game_starts_with_its_data_in_every_app_language(self):
        """The server refuses other game data for JP, and saving a Korean app language changes the next start."""
        started = []
        native = types.SimpleNamespace(go_start=lambda raw: started.append(json.loads(raw)))
        for region, language in (("jp", "ko"), ("jp", "en"), ("jp", "ja"), ("gl", "ko")):
            options = {"region": region, "language": language}
            runtime.start_go(native, options)
            self.assertEqual(options["language"], language)
        self.assertEqual([row["language"] for row in started], ["ja", "ja", "ja", "ko"])

    def test_a_second_app_says_that_the_first_one_has_the_ports(self):
        """Before anything is prepared, and again when the port is taken during the preparation."""
        from elichika_ios import listeners
        import socket
        for language, words in (("en", "Another app"), ("ko", "다른 앱"), ("ja", "別のアプリ"), ("zh", "Another app")):
            for held in (True, False):
                with self.subTest(language=language, held=held), tempfile.TemporaryDirectory() as directory, \
                     socket.create_server(("0.0.0.0", 0)) as other:
                    root, prepared = Path(directory), []
                    (root / "source").mkdir()
                    port = other.getsockname()[1]
                    if not held:
                        other.close()
                    refused = json.dumps({"error": {"code": "LISTEN_FAILED", "message": f"listen tcp 127.0.0.1:{port}: bind: address already in use"}})
                    native = types.SimpleNamespace(go_status=lambda: json.dumps({"state": "stopped", "phase": "stopped", "ready": False}),
                                                   go_start=lambda config: refused, go_stop=lambda: None, report_event=lambda event: None)
                    paths_before = list(sys.path)
                    with patch.object(runtime, "_native", native), patch.object(runtime, "_scope", None), \
                         patch.object(runtime, "_bootstrap_thread", None), patch.object(listeners, "PANEL_PORTS", ()), \
                         patch.object(runtime, "_state", {"phase": "stopped", "ready": False}), \
                         patch.object(runtime, "_prepare_data", side_effect=lambda config: prepared.append(1) or root), \
                         patch.dict(sys.modules, {"_elichika_ios": native}):
                        try:
                            runtime.start(json.dumps({"payload_root": str(root / "source"), "data_root": str(root), "core_only": True,
                                                      "region": "jp", "language": language, "listen_address": f"127.0.0.1:{port}",
                                                      "token": "a" * 64, "ready_token": "b" * 64, "startup_timeout": 5}))
                            runtime._bootstrap_thread.join(timeout=5)
                            result = json.loads(runtime.status())
                        finally:
                            if runtime._scope:
                                runtime._scope.uninstall()
                            sys.path[:] = paths_before
                    self.assertEqual(result["phase"], "failed")
                    self.assertIn(words, result["error"])
                    self.assertNotIn("PortInUse", result["error"])
                    self.assertEqual(len(prepared), 0 if held else 1)

    def test_every_go_start_refreshes_the_sifac_data_once_the_server_is_ready(self):
        import threading
        for phases, expected in (((("starting", False), ("starting", False), ("running", True)), ["/data"]),
                                 ((("starting", False), ("error", False)), [])):
            remaining, refreshed = iter(phases), []
            def status():
                phase, ready = next(remaining)
                return json.dumps({"phase": phase, "ready": ready})
            native = types.SimpleNamespace(go_start=lambda raw: "{}", go_status=status)
            with self.subTest(phases=phases), patch("time.sleep"), \
                 patch.dict(sys.modules, {"sifac_runtime_data": types.SimpleNamespace(refresh=refreshed.append)}):
                runtime.start_go(native, {"data_root": "/data"})
                for thread in threading.enumerate():
                    if thread.name == "sifac-runtime":
                        thread.join(5)
                self.assertEqual(refreshed, expected)
                self.assertIsNone(next(remaining, None))

    def test_stage_callback_is_absent_for_device_and_core_runtime(self):
        stages = []
        native = types.SimpleNamespace(probe_stage=stages.append)
        for simulator, core in ((False, False), (False, True), (True, True)):
            with self.subTest(simulator=simulator, core=core), patch.object(runtime, "_native", native), \
                 patch.object(runtime, "_state", {"simulator_probe_only": simulator, "core_only": core}):
                runtime._probe_stage("tls")
        self.assertEqual(stages, [])
        with patch.object(runtime, "_native", native), \
             patch.object(runtime, "_state", {"simulator_probe_only": True, "core_only": False}):
            runtime._probe_stage("tls")
            with self.assertRaisesRegex(ValueError, "Unknown Simulator diagnostic stage"):
                runtime._probe_stage("not-an-allowed-stage")
        self.assertEqual(stages, ["tls"])

    def test_failed_probe_does_not_emit_later_success_stages(self):
        from elichika_ios.probes import run
        stages = []
        result = run([], "a" * 64, Path("/unused-library"), progress=stages.append)
        self.assertFalse(result["ready"])
        self.assertEqual(stages, ["registries"])
        self.assertEqual(set(result["timings_seconds"]), {"registries"})
        self.assertIn("unavailable", result["error"])

    def test_simulator_maintenance_sequence_redacts_config_result(self):
        from elichika_ios.probes import lifecycle
        native = types.SimpleNamespace(state={"state": "ready", "ready": True, "generation": 1}, commands=[])
        native.go_status = lambda: json.dumps(native.state)
        def stop():
            native.commands.append("stop")
            native.state.update(state="stopped", ready=False, generation=2)
            return json.dumps(native.state)
        def command(raw):
            self.assertEqual(json.loads(raw)["command"], "config_read")
            native.commands.append("config_read")
            native.state.update(generation=3, job={"id": 3, "state": "succeeded", "result": {"admin_password": "private-password"}})
            return json.dumps(native.state)
        def start(raw):
            self.assertEqual(json.loads(raw)["web_token"], "private-token")
            native.commands.append("start")
            native.state.update(state="ready", ready=True, generation=4)
            return json.dumps(native.state)
        native.go_stop, native.go_command, native.go_start = stop, command, start
        modules = {"adminui": types.ModuleType("adminui"),
                   "adminui.serverctl": types.SimpleNamespace(_controller=types.SimpleNamespace(options={"web_token": "private-token"})),
                   "adminui.jobs": types.SimpleNamespace(MANAGER=types.SimpleNamespace(_active=0))}
        modules["adminui"].__path__ = []
        stages = []
        with patch.dict(sys.modules, modules):
            result = lifecycle(native, progress=stages.append)
        self.assertTrue(result["ready"], result)
        self.assertEqual(native.commands, ["stop", "config_read", "start"])
        self.assertEqual(result["generation_after"], 4)
        self.assertEqual(stages, ["go_stop", "config_read", "go_restart"])
        self.assertEqual(set(result["timings_seconds"]), set(stages))
        self.assertNotIn("private", json.dumps(result))

    def test_failed_maintenance_does_not_report_restart_or_completion(self):
        from elichika_ios.probes import lifecycle
        state = {"state": "ready", "ready": True}
        stages, calls = [], []
        native = types.SimpleNamespace(go_status=lambda: json.dumps(state))
        def stop():
            calls.append("stop")
            state.update(state="stopped", ready=False)
            return json.dumps(state)
        def command(raw):
            calls.append(json.loads(raw)["command"])
            return json.dumps({**state, "error": {"code": "READ_FAILED", "message": "Probe read failed"}})
        native.go_stop, native.go_command = stop, command
        modules = {"adminui": types.ModuleType("adminui"),
                   "adminui.serverctl": types.SimpleNamespace(_controller=types.SimpleNamespace(options={})),
                   "adminui.jobs": types.SimpleNamespace(MANAGER=types.SimpleNamespace(_active=0))}
        modules["adminui"].__path__ = []
        with patch.dict(sys.modules, modules):
            result = lifecycle(native, progress=stages.append)
        self.assertFalse(result["ready"])
        self.assertEqual(stages, ["go_stop", "config_read"])
        self.assertEqual(calls, ["stop", "config_read"])
        self.assertNotIn("restarted", result)
        self.assertIn("READ_FAILED", result["error"])

    def test_rejected_native_start_fails_without_waiting_for_unchanged_status(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, data = root / "source", root / "data"
            source.mkdir()
            data.mkdir()
            native = types.SimpleNamespace(
                go_status=lambda: json.dumps({"state": "stopped", "phase": "stopped", "ready": False}),
                go_start=lambda config: json.dumps({"error": {"code": "OPTIONS_INVALID", "message": "The selected region is invalid"}}),
                go_stop=lambda: None, report_event=lambda event: None)
            paths_before = list(sys.path)
            with patch.object(runtime, "_native", native), patch.object(runtime, "_scope", None), \
                 patch.object(runtime, "_bootstrap_thread", None), \
                 patch.object(runtime, "_state", {"phase": "stopped", "ready": False}), \
                 patch.object(runtime, "_prepare_data", return_value=data), \
                 patch.dict(sys.modules, {"_elichika_ios": native}):
                try:
                    runtime.start(json.dumps({"payload_root": str(source), "data_root": str(data), "core_only": True,
                                              "token": "a" * 64, "ready_token": "b" * 64, "startup_timeout": 60}))
                    runtime._bootstrap_thread.join(timeout=2)
                    self.assertFalse(runtime._bootstrap_thread.is_alive())
                    result = json.loads(runtime.status())
                    self.assertFalse(result["ready"])
                    self.assertEqual(result["phase"], "failed")
                    self.assertIn("OPTIONS_INVALID: The selected region is invalid", result["error"])
                finally:
                    if runtime._scope:
                        runtime._scope.uninstall()
                    sys.path[:] = paths_before

    def test_same_root_restart_reuses_scope_and_cross_root_is_refused(self):
        """Unit-test lifecycle boundaries; this fake native is not server proof."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, data, other = root / "source", root / "data", root / "other"
            for path in (source, data, other):
                path.mkdir()
            native = types.SimpleNamespace(server={"state": "stopped", "phase": "stopped", "ready": False})
            native.go_status = lambda: json.dumps(native.server)
            native.go_start = lambda config: native.server.update(state="ready", phase="running", ready=True)
            native.go_stop = lambda: native.server.update(state="stopped", phase="stopped", ready=False)
            native.report_event = lambda event: None
            configuration = {"payload_root": str(source), "data_root": str(data), "core_only": True,
                             "token": "a" * 64, "ready_token": "b" * 64}
            paths_before = list(sys.path)
            with patch.object(runtime, "_native", native), patch.object(runtime, "_scope", None), \
                 patch.object(runtime, "_bootstrap_thread", None), \
                 patch.object(runtime, "_state", {"phase": "stopped", "ready": False}), \
                 patch.object(runtime, "_prepare_data", return_value=data), \
                 patch.dict(sys.modules, {"_elichika_ios": native}):
                try:
                    runtime.start(json.dumps(configuration))
                    runtime._bootstrap_thread.join(timeout=2)
                    self.assertEqual(json.loads(runtime.status())["phase"], "core_ready")
                    original_scope = runtime._scope
                    runtime.stop()
                    runtime.start(json.dumps(configuration))
                    runtime._bootstrap_thread.join(timeout=2)
                    self.assertEqual(json.loads(runtime.status())["phase"], "core_ready")
                    self.assertIs(runtime._scope, original_scope)
                    runtime.stop()
                    with self.assertRaisesRegex(RuntimeError, "Close and reopen"):
                        runtime.start(json.dumps(dict(configuration, data_root=str(other))))
                finally:
                    if runtime._scope:
                        runtime._scope.uninstall()
                    sys.path[:] = paths_before

    def test_probe_evidence_omits_private_capabilities(self):
        native = types.SimpleNamespace(
            go_status=lambda: json.dumps({"ready": True, "phase": "running", "ready_token": "private-ready", "local_webui_token": "private-web"}),
            https_request=lambda *args: {"status": 200})
        with patch.object(runtime, "_native", native), \
             patch.object(runtime, "_state", {"phase": "ready", "ready": True, "tools_url": "private-url"}), \
             patch("elichika_ios.dependencies.probe", return_value={"ready": True}):
            result = runtime.probe()
        self.assertNotIn("private", result)
        self.assertTrue(json.loads(result)["tls_probe"])


if __name__ == "__main__":
    unittest.main()
