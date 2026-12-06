"""Chaquopy entry point: start the two stdlib web UIs in-process.

Called from PyServers.kt. The adminui (elichika dev tools) and webtools (SIFAS
modding tools) packages are pure-stdlib http.server apps; CI copies them into
this same python source dir (see .github/workflows/android.yml). We only set up
the working directory + a couple of env vars the tools expect, then run each
server's blocking loop on a daemon thread. Bind both listening sockets before
reporting readiness so a freshly opened WebView cannot race server startup.

Keeping all "what each tool does" logic in those Python packages (not in Kotlin)
is deliberate: adding or changing a tool is a Python-only change that shows up in
the WebView with no app rebuild logic to touch. See android/README.md.
"""
import os
import sys
import threading
import importlib
import mimetypes
from http.server import ThreadingHTTPServer

ADMIN_PORT = 8772   # elichika dev tools  (adminui)
MOD_PORT = 8770     # SIFAS modding tools (webtools)

_started = False
_lock = threading.Lock()
_servers = {}


def _bind_job_managers(server_cwd, modules):
    """Adapt both bundled panels without changing the modtools submodule.

    Native checks can import servers before launcher chdir. Replace their
    cached MANAGER references as well as the defining jobs modules, before any
    HTTP listener exists. An already active old manager must never be orphaned.
    """
    from adminui import jobs as guarded_jobs
    from webtools import jobs as mod_jobs
    from database_maintenance import BusyError

    manager = guarded_jobs.MANAGER
    for previous in [mod_jobs.MANAGER] + [module.MANAGER for module in modules.values()]:
        if previous is manager:
            continue
        # Both bundled managers expose this exact job API. Refuse an unknown
        # implementation instead of silently leaving an unguarded panel alive.
        with previous._lock:
            if (getattr(previous, "_active", 0)
                    or any(not job.is_done for job in previous._jobs.values())):
                raise BusyError()
    manager.bind_runtime_root(server_cwd)
    mod_jobs.MANAGER = manager
    for module in modules.values():
        module.MANAGER = manager


def _serve(module_name, server):
    try:
        server.serve_forever()
    except Exception as exc:  # keep the thread's failure visible in logcat
        print("[pyservers] %s crashed: %r" % (module_name, exc), flush=True)
    finally:
        server.server_close()


def _warm_model_readers():
    # UnityPy generates its reader classes on first import. Do this before the
    # WebView starts drawing a loading animation, while this worker owns startup.
    # Database-only tools can still open if optional model packages are missing.
    try:
        print("[pyservers] preparing model readers", flush=True)
        importlib.import_module("numpy")
        importlib.import_module("UnityPy")
        print("[pyservers] model readers ready", flush=True)
    except Exception as error:
        print("[pyservers] model readers unavailable: %r" % (error,), flush=True)


def start(server_cwd, sukusta_dir, lang="en", astcenc_bin=None, server_controller=None):
    """Start both web UIs once. server_cwd == the app files dir (also the elichika
    server's working dir, so adminui tools see the same serverdata.db/userdata.db).
    sukusta_dir is an app-writable external dir the modding tools read/write
    bundles from (extracted/, modded/, suit/). lang is the app's effective UI
    language (en/ko/ja) so the tool web UIs match the rest of the app. astcenc_bin
    is the bundled ASTC encoder (nativeLibraryDir/libastcenc.so) the texture tool
    shells out to for compressed (ASTC) texture import on-device."""
    global _started
    with _lock:
        if server_controller is not None:
            from adminui.serverctl import register_controller
            register_controller(server_controller)
        if _started:
            return
        os.makedirs(server_cwd, exist_ok=True)
        os.makedirs(sukusta_dir, exist_ok=True)
        # adminui tools resolve serverdata.db/userdata.db relative to cwd.
        os.chdir(server_cwd)
        # modding tools key off these (see is_termux()/SUKUSTA_DIR in the tools).
        os.environ["SUKUSTA_DIR"] = sukusta_dir
        os.environ.setdefault("HOME", server_cwd)
        os.environ["SIFAS_LANG"] = lang or "en"
        # DB backups go to the shared Download/sukusta/backup (same place as Termux)
        # so they are user-visible; database_backup.py / database_restore.py honour it.
        os.environ["SUKUSTA_BACKUP_ROOT"] = os.path.join(sukusta_dir, "backup")
        # bundled ASTC encoder for compressed texture import (webtools/tools/texture.py)
        if astcenc_bin:
            os.environ["ASTCENC_BIN"] = astcenc_bin

        _warm_model_readers()
        servers, threads = {}, []
        try:
            mimetypes.add_type("application/javascript", ".js")
            modules = {name: importlib.import_module(name)
                       for name in ("adminui.server", "webtools.server")}
            _bind_job_managers(server_cwd, modules)
            native_pack_roots = getattr(server_controller, "native_mv_pack_roots", None)
            for name, port in (("adminui.server", ADMIN_PORT), ("webtools.server", MOD_PORT)):
                module = modules[name]
                server = ThreadingHTTPServer(("127.0.0.1", port), module.Handler)
                server.daemon_threads = True
                if name == "webtools.server" and callable(native_pack_roots):
                    server.native_mv_pack_roots = native_pack_roots
                servers[name] = server
            # HTTPServer's constructor has already bound and listened. Clients
            # can connect immediately, even before the worker gets its CPU slice.
            for name, server in servers.items():
                thread = threading.Thread(target=_serve, args=(name, server), name=name, daemon=True)
                thread.start()
                threads.append((thread, server))
                print("[pyservers] started %s on 127.0.0.1:%d" %
                      (name, server.server_address[1]), flush=True)
        except Exception:
            # A failed bind must leave a clean retry, not half a running server.
            for thread, server in threads:
                server.shutdown()
                thread.join(timeout=2)
            for server in servers.values():
                server.server_close()
            raise
        _servers.update(servers)
        _started = True


def ports():
    return [ADMIN_PORT, MOD_PORT]


def _native_mv_lineup_options(lineup_json):
    if lineup_json is None:
        return {}
    import json

    def unique_fields(items):
        fields = dict(items)
        if len(fields) != len(items):
            raise ValueError("The original MV lineup repeats a field")
        return fields

    if type(lineup_json) is not str or not 0 < len(lineup_json) <= 2048:
        raise ValueError("The original MV lineup is invalid")
    lineup = json.loads(lineup_json, object_pairs_hook=unique_fields)
    if type(lineup) is not list or not 0 < len(lineup) <= 12:
        raise ValueError("The original MV lineup is invalid")
    return {"lineup": lineup}


def prepare_native_mv_packs(root, live_id, asset_id, stage_id, deck_type, destination, cancellation, lineup_json=None):
    """Prepare the Unity worker's stock packs for the in-app native editor."""
    from java import cast
    from webtools.core import mv_native_cache

    cancelled = cast("Ljava/util/function/BooleanSupplier;", cancellation).getAsBoolean
    receipt = mv_native_cache.prepare_native_mv_packs(root, live_id=live_id, asset_id=asset_id,
                                                      stage_id=stage_id, deck_type=deck_type, destination=destination,
                                                      cancelled=cancelled, **_native_mv_lineup_options(lineup_json))
    return receipt["packCount"]


def prepare_native_mv_stock_packs(root, live_id, asset_id, stage_id, deck_type, destination,
                                  catalog_directory, catalog_ready, cancellation, lineup_json=None):
    """Publish one app-owned snapshot for the private server and pack resolver."""
    from pathlib import Path

    from java import cast
    from mv_studio_stock import prepare_stock_mv_snapshot
    from webtools.core import mv_native_cache

    options = _native_mv_lineup_options(lineup_json)
    cancelled = cast("Ljava/util/function/BooleanSupplier;", cancellation).getAsBoolean
    catalog = Path(catalog_directory)
    snapshot = prepare_stock_mv_snapshot(root, asset_id=asset_id, destination=catalog, cancelled=cancelled)
    if (snapshot["assetId"] != asset_id or not snapshot["stockKey"] or
            catalog != catalog.resolve(strict=True) or Path(snapshot["catalogPath"]) != catalog):
        raise ValueError("The original MV snapshot does not match its request")
    if cancelled():
        raise InterruptedError("Original MV snapshot cancelled")
    cast("Ljava/lang/Runnable;", catalog_ready).run()
    receipt = mv_native_cache.prepare_native_mv_packs(
        root, live_id=live_id, asset_id=asset_id, stage_id=stage_id, deck_type=deck_type,
        destination=destination, cancelled=cancelled, catalog_path=catalog, **options,
    )
    return receipt["packCount"]


def apply_payload_with_progress(root, payload, previous, revision, mode, manifest, observer,
                                memory_budget_bytes=None):
    """Keep Java callbacks display-only; the journal remains authoritative."""
    from payload_revision import apply_json
    from payload_upgrade_progress import ProgressReporter
    options = {"progress": ProgressReporter(observer.onProgress)}
    # Zero is the native bridge's unavailable-memory sentinel. Preserve other
    # values so the core can refuse invalid bool/negative budgets explicitly.
    if type(memory_budget_bytes) is int and memory_budget_bytes == 0:
        memory_budget_bytes = None
    if memory_budget_bytes is not None:
        options["memory_budget_bytes"] = memory_budget_bytes
    return apply_json(root, payload, previous, revision, mode, manifest, **options)
