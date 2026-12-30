"""Standard-library HTTP server for the elichika admin panel.

ThreadingHTTPServer + a small router. Tool runs execute on background threads
(JobManager) and stream log/progress to the browser over SSE. A /api/options
endpoint backs the dynamic dropdowns (backup list, costume list).

The tools here change and restore the server's databases, so every request must
come from this panel itself: see Handler._refuse_foreign_request.
"""
import ipaddress
import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from adminui import i18n
from adminui.jobs import MANAGER
from adminui.tools import registry

WEB_DIR = Path(__file__).resolve().parent / "web"


class Handler(BaseHTTPRequestHandler):
    server_version = "adminui/0.1"

    def log_message(self, fmt, *args):  # noqa: A003
        pass

    def _send_json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, data, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _query(self):
        return {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}

    def _lang(self):
        """UI language: ?lang= override, else SIFAS_LANG (set by the app to the
        user's chosen language), else English."""
        return self._query().get("lang") or os.environ.get("SIFAS_LANG") or "en"

    def _read_json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except json.JSONDecodeError:
            return {}

    def _names_this_server(self):
        """Whether Host is one IP address of this server, or localhost for a loopback one.

        A web page whose own name is pointed at 127.0.0.1 (DNS rebinding) can read every answer, but its browser still
        sends that name. The port is not compared: adb and SSH forward this panel under another number.
        """
        hosts = self.headers.get_all("Host", [])
        try:
            host = urlsplit("//" + hosts[0]) if len(hosts) == 1 else None
            if (host is None or host.port == 0 or host.path or host.query or host.fragment
                    or host.username is not None or host.password is not None):
                return False
            bound = ipaddress.ip_address(self.server.server_address[0])
            if (host.hostname or "").lower() == "localhost":
                return bound.is_loopback or bound.is_unspecified
            address = ipaddress.ip_address(host.hostname or "")
        except ValueError:
            return False
        return bound.is_unspecified or address == bound or bound.is_loopback and address.is_loopback

    def _is_from_this_panel(self):
        """Whether a POST comes from this panel's own page, or from a program that is no browser and names no origin."""
        origins = self.headers.get_all("Origin", [])
        if len(origins) > 1 or self.headers.get("Sec-Fetch-Site") == "cross-site":
            return False
        return not origins or origins[0].lower() in {
            scheme + "://" + self.headers.get("Host", "").lower() for scheme in ("http", "https")}

    def _refuse_foreign_request(self, *, write=False):
        """Answer 403 and return True unless the request names this server and a write comes from its own page."""
        if not self._names_this_server():
            error = "Open the database admin page by IP address, for example http://127.0.0.1:8772/."
        elif write and not self._is_from_this_panel():
            error = "This request came from another page. Open the database admin page itself and try again."
        else:
            return False
        self.close_connection = True  # the body, if any, stays unread
        # Shown as it is in a browser tab that opened the page under another name, so not as \u escapes.
        body = json.dumps({"error": i18n.tr(error, self._lang())}, ensure_ascii=False).encode("utf-8")
        self._send_bytes(body, "application/json; charset=utf-8", status=403)
        return True

    def do_GET(self):  # noqa: N802
        path = urlsplit(self.path).path
        try:
            if self._refuse_foreign_request():
                return None
            if path in ("/", "/index.html"):
                return self._serve_file(WEB_DIR / "index.html")
            if path.startswith("/ui/"):
                return self._serve_static(path[len("/ui/"):])
            if path.startswith("/static/"):
                return self._serve_thumbnail_static(path[len("/static/"):])
            if path.startswith("/api/viewer/model/"):
                return self._thumbnail_model(path[len("/api/viewer/model/"):])
            if path == "/api/sifac-updates":
                from adminui.jobs import sifac_updates
                return self._send_json(sifac_updates.status())
            if path == "/api/tools":
                region = registry.own_region()
                return self._send_json({"tools": registry.public_tools(self._lang()), **({"region": region} if region else {})})
            if path == "/api/game-quality":
                from adminui.tools.game_quality import get_game_quality
                from database_maintenance import BusyError
                try:
                    return self._send_json(get_game_quality(self._query(), self._lang()))
                except BusyError as error:
                    return self._send_json({"error": str(error), "retryable": True}, status=409)
                except ValueError as error:
                    return self._send_json({"error": str(error)}, status=400)
            if path == "/api/i18n":
                lang = self._lang()
                return self._send_json({
                    "lang": lang,
                    "strings": i18n.all_strings(lang),
                    "languages": i18n.language_options(),
                })
            if path.startswith("/api/options/"):
                return self._api_options(path[len("/api/options/"):])
            if path.startswith("/api/sifac-stage/"):
                from adminui.tools import sifac
                picture = sifac.picture(path[len("/api/sifac-stage/"):])
                return (self._send_bytes(picture, "image/png") if picture
                        else self._send_json({"error": "not found"}, status=404))
            if path.startswith("/api/jobs/") and path.endswith("/events"):
                return self._api_events(path[len("/api/jobs/"):-len("/events")])
            return self._send_json({"error": "not found"}, status=404)
        except (BrokenPipeError, ConnectionResetError):
            return None
        except Exception as exc:  # noqa: BLE001
            return self._send_json({"error": str(exc)}, status=500)

    def do_POST(self):  # noqa: N802
        path = urlsplit(self.path).path
        try:
            if self._refuse_foreign_request(write=True):
                return None
            if path == "/api/sifac-updates":
                from adminui.jobs import sifac_updates
                if int(self.headers.get("Content-Length") or 0)>128:
                    return self._send_json({}, status=413)
                return self._send_json(sifac_updates.status(self._read_json_body().get("action")))
            if path.startswith("/api/addon-files/"):
                return self._api_addon_file(path[len("/api/addon-files/"):])
            if path == "/api/costume-thumbnail/plan":
                return self._api_costume_thumbnail("plan")
            if path in ("/api/viewer/thumbnail/model", "/api/viewer/thumbnail/render"):
                return self._api_costume_thumbnail(path.rsplit("/", 1)[1])
            if path.startswith("/api/run/"):
                return self._api_run(path[len("/api/run/"):])
            if path.startswith("/api/jobs/") and path.endswith("/cancel"):
                ok = MANAGER.cancel(path[len("/api/jobs/"):-len("/cancel")])
                return self._send_json({"ok": ok})
            return self._send_json({"error": "not found"}, status=404)
        except Exception as exc:  # noqa: BLE001
            return self._send_json({"error": str(exc)}, status=500)

    def _serve_file(self, fpath: Path, content_type=None):
        if not fpath.is_file():
            return self._send_json({"error": "not found"}, status=404)
        if content_type is None:
            content_type = mimetypes.guess_type(str(fpath))[0] or "application/octet-stream"
        self._send_bytes(fpath.read_bytes(), content_type)

    def _api_addon_file(self, tool_id):
        from adminui.addon_files import UploadError, receive_batch, receive_upload
        try:
            if tool_id.endswith("/batch"):
                return self._send_json(receive_batch(self, tool_id[:-len("/batch")]))
            return self._send_json(receive_upload(self, tool_id))
        except UploadError as error:  # shown under the Add files button
            return self._send_json({"error": i18n.tr(str(error), self._lang())}, status=error.status)

    def _serve_static(self, rel):
        import posixpath
        rel = posixpath.normpath(unquote(rel)).lstrip("/")
        return self._serve_inside(WEB_DIR / "ui", rel)

    def _serve_inside(self, folder: Path, rel):
        """A file of one folder, also on Windows, where "\\" and "C:" in the name form a path.

        Such a name is refused by its text: looking up "\\\\host\\share" can already send the Windows login there.
        """
        folder = folder.resolve()
        if any(mark in rel for mark in "\\:\0") or not (target := (folder / rel).resolve()).is_relative_to(folder):
            return self._send_json({"error": "forbidden"}, status=403)
        return self._serve_file(target)

    def _serve_thumbnail_static(self, rel):
        """Serve allowlisted shared UI scripts and thumbnail resources."""
        from adminui.tools.costume_thumbnail import ensure_webtools
        ensure_webtools()
        from webtools.server import WEB_DIR as tools_web
        from pathlib import PurePosixPath
        rel = unquote(rel)
        shared = {"vendor/three-r128/three.min.js", "vendor/three-r128/GLTFLoader.js",
                  "platform.js", "sifas-material.js", "viewer-quality.js", "viewer-thumbnails.js"}
        parts = PurePosixPath(rel).parts
        template = (len(parts) == 2 and parts[0] == "thumbnail-sdk" and
                    PurePosixPath(parts[1]).suffix in (".png", ".json"))
        if rel not in shared and not template:
            return self._send_json({"error": "not found"}, status=404)
        return self._serve_inside(tools_web / "static" / parts[0] if template else tools_web / "static",
                                  parts[1] if template else rel)

    def _thumbnail_model(self, name):
        import re
        if not re.fullmatch(r"[a-f0-9]{32}\.glb", name):
            return self._send_json({"error": "Model preview was not found."}, status=404)
        from adminui.tools.costume_thumbnail import ensure_webtools
        ensure_webtools()
        from webtools.core import model_viewer
        data = model_viewer.get_model(name[:-4])
        if data is None:
            return self._send_json({"error": "Model preview expired. Render the thumbnail again."}, status=404)
        return self._send_bytes(data, "model/gltf-binary")

    def _api_costume_thumbnail(self, operation):
        from adminui.tools import costume_thumbnail
        costume_thumbnail.ensure_webtools()
        from webtools.core import model_viewer, viewer_thumbnails
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if (self.headers.get("Transfer-Encoding") or not 0 < length <= 4 * 1024 * 1024
                    or self.headers.get_content_type() != "application/json"):
                raise ValueError("Send a bounded JSON thumbnail request.")
            origin = self.headers.get("Origin")
            if origin is not None and origin != "http://" + self.headers.get("Host", ""):
                return self._send_json({"error": "Invalid thumbnail request origin."}, status=403)
            params = json.loads(self.rfile.read(length).decode("utf-8"))
            if not isinstance(params, dict):
                raise ValueError("Send a JSON object for the thumbnail request.")
            handler = {"plan": lambda values: costume_thumbnail.plan(values, lang=self._lang(), server_note=True),
                       "model": viewer_thumbnails.model, "render": viewer_thumbnails.store}[operation]
            return self._send_json(handler(params))
        except model_viewer.ViewerBusyError as error:
            return self._send_json({"error": str(error)}, status=409)
        except PermissionError as error:
            return self._send_json({"error": str(error)}, status=403)
        except TimeoutError as error:
            return self._send_json({"error": str(error)}, status=503)
        except (ValueError, TypeError, KeyError, OSError) as error:
            return self._send_json({"error": str(error)}, status=400)

    def _api_options(self, tool_id):
        tool = registry.get_tool(tool_id)
        if not tool or "options" not in tool:
            return self._send_json({"options": []})
        try:
            return self._send_json({"options": tool["options"](self._query())})
        except Exception as exc:  # noqa: BLE001
            return self._send_json({"options": [], "error": str(exc)})

    def _api_run(self, tool_id):
        tool = registry.get_tool(tool_id)
        if not tool:
            return self._send_json({"error": f"unknown tool: {tool_id}"}, status=404)
        params = self._read_json_body()
        # Make the request UI language available to tools (e.g. localized costume
        # names / output filenames), matching how options requests carry ?lang=.
        # A form field named "lang" (none today) would take precedence.
        params.setdefault("lang", self._lang())
        job = MANAGER.create(tool_id, lang=params.get("lang"))
        run_fn = tool["run"]
        MANAGER.run_async(job, lambda j: run_fn(j, params))
        return self._send_json({"job_id": job.id})

    def _api_events(self, job_id):
        job = MANAGER.get(job_id)
        if not job:
            return self._send_json({"error": "unknown job"}, status=404)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")  # disable any proxy buffering
        self.send_header("Connection", "close")
        self.end_headers()
        # Prime the pipe with padding so Android WebViews that buffer a streamed
        # response deliver events live instead of all at once when the job ends.
        self.wfile.write(b":" + b" " * 2048 + b"\n\n")
        self.wfile.flush()
        index = 0
        try:
            while True:
                event = job.event_at(index, timeout=2.0)
                if event is None:
                    if job.is_done and index >= job.event_count:
                        break
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
                    continue
                self.wfile.write(f"data: {json.dumps(event)}\n\n".encode("utf-8"))
                self.wfile.flush()
                index += 1
                if event.get("type") == "done":
                    break
        except (BrokenPipeError, ConnectionResetError):
            return None


def _check_on_launch():
    from adminui.jobs import sifac_updates
    try:
        # Only the in-process management runtime can run this timer.
        # Suspended apps catch up on resume. Nothing is scheduled with the OS.
        sifac_updates.status()
        with sifac_updates.lock:
            due=sifac_updates.data.get("attempt",0)+86400
            delay=max(60, min(86400, due-__import__("time").time())) if sifac_updates.data.get("auto",True) else 86400
    except Exception:
        delay=3600
    timer=_threading.Timer(delay,_check_on_launch)
    timer.daemon=True
    timer.start()

import threading as _threading
_first_check=_threading.Timer(8,_check_on_launch)
_first_check.daemon=True
_first_check.start()

def serve(host: str, port: int):
    mimetypes.add_type("application/javascript", ".js")
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
