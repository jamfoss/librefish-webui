#!/usr/bin/env python3
"""End-to-end test of server.py against a fresh database.

Starts the real server (with the real librefish program) on a free port,
then adds, edits, renames, uploads an image, deletes, and checks the error
and safety paths through the same HTTP API the pages use.

    python3 tests/test_server.py                 # librefish from PATH
    LIBREFISH=/path/to/librefish python3 tests/test_server.py

Exit status 0 when every check passes.
"""
import base64
import http.client
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
LIBREFISH = os.environ.get("LIBREFISH") or shutil.which("librefish")
failures = []


def check(name, ok, detail=""):
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        failures.append(name)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, db, out, *extra):
        self.port = free_port()
        self.proc = subprocess.Popen(
            [sys.executable, str(HERE / "server.py"), "--db", db, "--out", out, "--port", str(self.port),
             "--librefish", LIBREFISH, "--counts", os.path.join(os.path.dirname(db), "counts.json"), *extra],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        self.log = []
        deadline = time.time() + 60
        for line in self.proc.stdout:
            self.log.append(line)
            if line.startswith("LibreFish web UI:"):
                break
            if time.time() > deadline:
                break
        if self.proc.poll() is not None:
            raise SystemExit("server did not start:\n" + "".join(self.log))

    def request(self, method, path, body=None, headers=None, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=120)
        h = {"Host": host or f"127.0.0.1:{self.port}"}
        h.update(headers or {})
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
            h.setdefault("Content-Type", "application/json")
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        try:
            return r.status, json.loads(data)
        except ValueError:
            return r.status, data.decode("utf-8", "replace")

    def save(self, table, data, original="", images=None, **kw):
        return self.request("POST", "/api/entry", {"table": table, "original": original,
                                                   "data": data, "images": images or {}}, **kw)

    def stop(self):
        self.proc.terminate()
        self.proc.wait(10)


def png_bytes():
    try:
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (80, 40), (120, 120, 120)).save(buf, "PNG")
        return buf.getvalue()
    except ImportError:          # a 1x1 grey PNG
        return base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAAAAAA6fptVAAAACklEQVR4nGNoAAAAggCBd81ytgAAAABJRU5ErkJggg==")


def main():
    if not LIBREFISH:
        raise SystemExit("librefish not found: install librefish-utils or set LIBREFISH")
    tmp = tempfile.mkdtemp(prefix="lf-webui-test-")
    db, out = os.path.join(tmp, "test.db"), os.path.join(tmp, "build")
    srv = Server(db, out, "--init", "--identify", "mock")
    try:
        s, j = srv.request("GET", "/api/status")
        check("status: editing on", s == 200 and j.get("edit") is True, j)
        s, _ = srv.request("GET", "/index.html")
        check("home page served", s == 200, s)

        s, j = srv.save("bait", {"name": "Red Worm", "bait_type": "live"})
        check("add a bait", s == 200 and j.get("result") == "added", j)
        s, _ = srv.request("GET", "/bait/red_worm.html")
        check("bait page built", s == 200, s)
        s, j = srv.save("lure", {"name": "Spinner", "lure_type": "spinner", "weight_min": 3, "weight_max": 7})
        check("add a lure", s == 200 and j.get("result") == "added", j)

        fish = {"scientific_name": "Lepomis testus", "common_name": "Test Sunfish", "family": "Centrarchidae",
                "genus": "Lepomis", "water_type": "freshwater", "record_length": 30, "active_months": [5, 6],
                "baits": ["Red Worm"], "lures": ["Spinner"], "description": "A test fish. It is small.",
                "sources": "Test source one\nTest source two",
                "geo": [{"latitude": 40.29, "longitude": -76.67, "radius_meters": 3000, "country": "US",
                         "label": "Swatara Creek (PA)"}]}
        s, j = srv.save("fish", fish)
        check("add a fish", s == 200 and j.get("result") == "added" and j.get("url") == "fish/lepomis_testus.html", j)
        s, page = srv.request("GET", "/fish/lepomis_testus.html")
        check("fish page built, links its bait", s == 200 and "Red Worm" in page and "Swatara Creek" in page, s)
        s, page = srv.request("GET", "/index.html")
        check("fish in the A-Z index", s == 200 and "Test Sunfish" in page, s)
        s, page = srv.request("GET", "/family/centrarchidae.html")
        check("family created and built", s == 200, s)

        s, j = srv.request("GET", "/api/entry?table=fish&name=Lepomis%20testus")
        check("load an entry", s == 200 and j.get("record_length") == 30 and j.get("baits") == ["Red Worm"], j)

        s, j = srv.save("fish", {"common_name": "Renamed Sunfish", "record_length": None, "baits": []},
                        original="Lepomis testus")
        check("modify: change, clear a value, clear a list", s == 200 and j.get("result") == "updated", j)
        s, j = srv.request("GET", "/api/entry?table=fish&name=Lepomis%20testus")
        check("modify saved only what was sent",
              j.get("common_name") == "Renamed Sunfish" and j.get("record_length") is None
              and not j.get("baits") and j.get("lures") == ["Spinner"] and j.get("active_months") == [5, 6], j)

        s, j = srv.save("fish", {"scientific_name": "Lepomis renamus"}, original="Lepomis testus")
        check("rename", s == 200 and j.get("url") == "fish/lepomis_renamus.html", j)
        s, _ = srv.request("GET", "/fish/lepomis_renamus.html")
        s2, _ = srv.request("GET", "/fish/lepomis_testus.html")
        check("renamed page moves", s == 200 and s2 == 404, (s, s2))

        img = {"name": "t.png", "data": base64.b64encode(png_bytes()).decode()}
        s, j = srv.save("fish", {}, original="Lepomis renamus", images={"thumbnail": img})
        check("upload a thumbnail", s == 200 and j.get("result") == "updated", j)
        s, j = srv.request("GET", "/api/entry?table=fish&name=Lepomis%20renamus")
        check("thumbnail stored, bytes not sent back",
              isinstance(j.get("thumbnail"), dict) and "base64" not in j["thumbnail"], j.get("thumbnail"))
        s, page = srv.request("GET", "/fish/lepomis_renamus.html")
        check("thumbnail on the page", s == 200 and "img/fish/lepomis_renamus" in page, s)
        s, j = srv.save("fish", {}, original="Lepomis renamus", images={"thumbnail": None})
        s, j = srv.request("GET", "/api/entry?table=fish&name=Lepomis%20renamus")
        check("remove a thumbnail", not j.get("thumbnail"), j.get("thumbnail"))

        # errors come back as messages, nothing is saved
        s, j = srv.save("fish", {"water_type": "lava"}, original="Lepomis renamus")
        check("bad value refused with the CLI's message", s == 400 and "water_type" in j.get("error", ""), (s, j))
        s, j = srv.save("bait", {"name": "Red Worm", "bait_type": "dead"})
        check("duplicate name refused", s == 409, (s, j))
        s, j = srv.save("bait", {"name": "X", "colour": "red"})
        check("unknown field refused", s == 400 and "colour" in j.get("error", ""), (s, j))
        s, j = srv.save("dragon", {"name": "X"})
        check("unknown table refused", s == 400, (s, j))
        s, j = srv.save("fish", {"common_name": "Nobody"}, original="Nonexistent fishus")
        check("modify a missing entry: 404", s == 404, (s, j))
        s, j = srv.save("fish", {}, original="Lepomis renamus",
                        images={"thumbnail": {"name": "x.png", "data": base64.b64encode(b"not an image").decode()}})
        check("not an image refused", s == 415, (s, j))
        s, j = srv.save("fish", {}, original="Lepomis renamus", images={"thumbnail": {"name": "x", "data": "@@@"}})
        check("bad base64 refused", s == 400, (s, j))

        # a name that looks like an option: changes go by id
        s, j = srv.save("bait", {"name": "-F trick", "bait_type": "live"})
        check("add a name starting with '-'", s == 200, (s, j))
        s, j = srv.request("POST", "/api/delete", {"table": "bait", "name": "-F trick"})
        check("delete a name starting with '-'", s == 200, (s, j))

        # safety: only this server's own pages may change anything
        s, j = srv.save("bait", {"name": "Evil"}, headers={"Origin": "http://evil.example"})
        check("other site's Origin refused", s == 403, (s, j))
        s, j = srv.request("GET", "/api/entry?table=fish&name=Lepomis%20renamus", host="evil.example:80")
        check("DNS-rebinding Host refused (read)", s == 403, (s, j))
        s, j = srv.save("bait", {"name": "Evil"}, host="evil.example")
        check("DNS-rebinding Host refused (write)", s == 403, (s, j))
        s, j = srv.request("POST", "/api/entry", body=b'{"table":"bait","data":{"name":"Evil"}}',
                           headers={"Content-Type": "text/plain"})
        check("form-style (text/plain) POST refused", s == 415, (s, j))
        s, j = srv.request("OPTIONS", "/api/entry")
        check("no CORS preflight answer", s >= 400, s)
        s, j = srv.request("GET", "/api/status", host=f"localhost:{srv.port}")
        check("localhost name accepted", s == 200, (s, j))

        # "What fish is this?" with the mock provider
        s, j = srv.request("GET", "/api/identify")
        check("identify: enabled (mock)", s == 200 and j.get("enabled") is True, j)
        s, j = srv.request("POST", "/api/identify", body=png_bytes(), headers={"Content-Type": "image/png"})
        check("identify: answers", s == 200 and j.get("result", {}).get("is_fish") is True, (s, j))
        s, j = srv.request("POST", "/api/identify", body=png_bytes(),
                           headers={"Content-Type": "image/png", "Origin": "http://evil.example"})
        check("identify: other site refused", s == 403, s)

        s, j = srv.request("POST", "/api/delete", {"table": "fish", "name": "Lepomis renamus"})
        check("delete a fish", s == 200 and j.get("result") == "deleted", j)
        s, _ = srv.request("GET", "/fish/lepomis_renamus.html")
        check("deleted page gone", s == 404, s)
        s, j = srv.request("POST", "/api/delete", {"table": "fish", "name": "Lepomis renamus"})
        check("delete again: 404", s == 404, (s, j))
    finally:
        srv.stop()

    ro = Server(db, out, "--read-only", "--identify", "off")
    try:
        s, j = ro.request("GET", "/api/status")
        check("read-only: status says no editing", s == 200 and j.get("edit") is False, j)
        s, j = ro.save("bait", {"name": "Nope"})
        check("read-only: change refused", s == 403, (s, j))
        s, j = ro.request("GET", "/api/identify")
        check("identify off: 503 with a reason", s == 503 and j.get("error"), (s, j))
    finally:
        ro.stop()

    lan = Server(db, out, "--bind", "0.0.0.0", "--identify", "off")
    try:
        s, j = lan.request("GET", "/api/status", host=f"192.168.1.20:{lan.port}")
        check("LAN: a LAN address may browse", s == 200 and j.get("edit") is False, (s, j))
        s, j = lan.save("bait", {"name": "Nope"}, host=f"192.168.1.20:{lan.port}")
        check("LAN: no edits without --lan-edits", s == 403, (s, j))
    finally:
        lan.stop()

    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{'all checks passed' if not failures else str(len(failures)) + ' check(s) FAILED'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
