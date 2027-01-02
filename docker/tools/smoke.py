"""Exercise a disposable container. Never use this on an existing installation."""
import argparse
import base64
import http.client
import json
from pathlib import Path
import ssl
import time
from urllib.parse import quote
import uuid


class Client:
    def __init__(self, args):
        self.host = args.host
        self.ssl = ssl.create_default_context(cafile=str(args.ca)) if args.ca else None
        if self.host != "127.0.0.1" and self.ssl is None:
            raise ValueError("Supply the trusted certificate with --ca")
        self.auth = "Basic " + base64.b64encode(b"admin:" + args.password.read_bytes().strip()).decode()

    def fetch(self, port, path, data=None, *, expected=(200,), anonymous=False, origin=None):
        conn = (http.client.HTTPSConnection(self.host, port, timeout=120, context=self.ssl)
                if self.ssl else http.client.HTTPConnection(self.host, port, timeout=120))
        headers = {} if anonymous else {"Authorization": self.auth}
        if data is not None:
            scheme = "https" if self.ssl else "http"
            headers["Origin"] = origin or f"{scheme}://{self.host}:{port}"
            if isinstance(data, bytes):
                headers["Content-Type"] = "application/octet-stream"
            else:
                data = json.dumps(data).encode()
                headers["Content-Type"] = "application/json"
        try:
            conn.request("GET" if data is None else "POST", path, data, headers)
            response = conn.getresponse()
            body = response.read()
            if response.status not in expected:
                raise RuntimeError(f"{port} {path.split('?')[0]} got HTTP {response.status}, expected {expected}")
            return body
        finally:
            conn.close()

    def get(self, *args, **kwargs):
        return json.loads(self.fetch(*args, **kwargs))

    def ready(self):
        for _ in range(240):
            try:
                if b"Running" in self.fetch(8772, "/server"):
                    return
            except (ConnectionError, http.client.RemoteDisconnected):
                pass
            time.sleep(2)
        raise RuntimeError("Server did not start")

    def job(self, port, name, fields):
        job = self.get(port, "/api/run/" + name, fields)["job_id"]
        raw = self.fetch(port, f"/api/jobs/{job}/events")
        events = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith(b"data: ")]
        if events[-1].get("status") != "done":
            raise RuntimeError(f"Job {name} failed. Check container logs.")
        return events[-1]["summary"]


def exercise(client):
    client.ready()
    for port, count in [(8772, 33), (8770, 24)]:
        for route in ("/", "/api/tools", "/api/jobs/invalid/events", "/api/download?path=/"):
            client.fetch(port, route, expected=(401,), anonymous=True)
        client.fetch(port, "/api/run/unknown", {}, expected=(401,), anonymous=True)
        client.fetch(port, "/api/run/unknown", {}, expected=(403,), origin="https://outside.invalid")
        tools = client.get(port, "/api/tools")["tools"]
        ids = {t["id"] for t in tools}
        if len(ids) < count or len(ids) != len(tools):
            raise RuntimeError(f"Incomplete tool list on {port}")
        print(f"{port} has {len(ids)} unique tools. Authentication and origin checks passed.")
    for path in ("/", "/data", "/library/../data", "/opt/elichika", "/run/tools-secrets"):
        client.fetch(8770, "/api/fs/list?path=" + quote(path), expected=(403,))
    for path in ("/data/config.json", "/library/../data/userdata.db", "/run/tools-secrets/password",
                 "/library/.env", "/library/config.json", "/library/backup.db"):
        client.fetch(8770, "/api/download?path=" + quote(path), expected=(403,))
    roots = client.get(8770, "/api/fs/roots")["roots"]
    if not roots or any(not Path(item["path"]).is_relative_to("/library") for item in roots):
        raise RuntimeError("Unexpected file access root")
    payload = b"NAS tools round-trip"
    target = client.get(8770, "/api/fs/import-file?name=test.zip", payload)["path"]
    if not target.startswith("/library/") or client.fetch(8770, "/api/download?path=" + quote(target)) != payload:
        raise RuntimeError("Modding file round trip failed")
    route = "/api/addon-files/install_camera"
    client.fetch(8772, route + "/batch", {"files": [{"name": "../sample.zip", "size": 2}]}, expected=(400,))
    name = uuid.uuid4().hex + ".zip"
    token = client.get(8772, route + "/batch", {"files": [{"name": name, "size": len(payload)}]})["token"]
    dest = client.get(8772, f"{route}?name={name}&batch={token}&index=0", payload)["file"]["value"]
    if client.fetch(8770, "/api/download?path=/library/addons/" + quote(dest)) != payload:
        raise RuntimeError("Shared add-on directory check failed")
    print("Private path checks and both upload routes passed.")
    for region in ("gl", "jp"):
        settings = client.get(8772, "/api/game-quality?region=" + region)
        catalog = client.get(8770, "/api/mv-studio/catalog?region=" + region)
        if settings["region"] != region or catalog["region"] != region or not catalog["songs"]:
            raise RuntimeError("Invalid region or empty catalog")
        print(region, len(catalog["songs"]), "MV catalog entries")
    if not client.get(8770, "/api/mv-studio/songs")["encoder"]:
        raise RuntimeError("MV Studio codec missing")
    print(client.job(8770, "character_info", {"character": "all"}))
    print(client.job(8772, "backup", {"stop_server": False}))
    if b"Stopped" not in client.fetch(8772, "/server"):
        raise RuntimeError("Server still running after backup")
    options = client.get(8772, "/api/options/restore")["options"]
    backup = max(item["value"] for item in options if "_pre_restore" not in item["value"])
    print(client.job(8772, "restore", {"backup": backup}))
    client.fetch(8772, "/server/start", {}, expected=(303,))
    client.ready()
    print("Restart passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--ca", type=Path)
    parser.add_argument("--password", type=Path, required=True)
    parser.add_argument("--disposable", action="store_true", required=True,
                        help="Confirm these are throwaway data and library mounts")
    exercise(Client(parser.parse_args()))
