#!/usr/bin/env python3
"""server.py - run the LibreFish web UI on your own computer.

Builds the site from your database, serves it, and makes the two things a
plain folder of pages cannot do work:

  - adding, editing and deleting entries (the "Add" page and the "Edit this
    entry" buttons). The server never writes to the database itself: it
    hands every change to the `librefish` program from librefish-utils (as
    JSON, the CLI's own import format), which checks it with the same rules
    as on the command line. Then it rebuilds the pages.
  - "What fish is this?": the photo goes to an AI service with your API key,
    which stays here on the server and never reaches the browser.

    python3 server.py --db ~/fishing/librefish.db           # open http://127.0.0.1:8000
    python3 server.py --db ~/fishing/librefish.db --init    # create it first if missing
    python3 server.py --db FILE --read-only                 # browse only, no editing
    python3 server.py --db FILE --identify mock             # test "What fish?" without a key

Needs python3 and librefish (librefish-utils) on PATH or --librefish.
"What fish is this?" also needs Pillow and the anthropic package, and an API
key (see docs/USAGE.md).

API (JSON; used by the pages, local only):
    GET  /api/status                    what this server can do
    GET  /api/entry?table=T&name=N      one entry, as `librefish T export`
    POST /api/entry   {"table", "original", "data", "images"}   add or modify
    POST /api/delete  {"table", "name"}                         delete
    GET  /api/identify, POST /api/identify (body: the photo)    see fishid.py
"""
import argparse
import base64
import functools
import ipaddress
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import build

HERE = Path(__file__).resolve().parent
MAX_JSON_BYTES = 32 * 1024 * 1024        # an entry with two photos, base64 encoded
MAX_IMAGE_BYTES = 12 * 1024 * 1024       # one photo, decoded
IMAGE_FIELDS = ("thumbnail", "primary_photo")
NOT_EDITABLE = ("photos",)               # photo lists: CLI only for now
# table -> (database table, the column that names an entry)
NAME_COLUMN = {"fish": ("fish", "scientific_name"), "bait": ("baits", "name"),
               "lure": ("lures", "name"), "rod": ("rods", "name"),
               "family": ("families", "name"), "genus": ("genera", "name")}


class UserError(Exception):
    """A problem to show on the page, with its HTTP status."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- the database side

class Library:
    """One LibreFish database: read it, change it through `librefish`,
    and keep the built site in step with it."""

    def __init__(self, db, out, librefish):
        self.db = str(Path(db).resolve())
        self.out = Path(out).resolve()
        self.librefish = librefish
        self.lock = threading.Lock()          # one change (and rebuild) at a time
        self.fields = {t: {f["key"] for f in fs} for t, fs in build.load_fields().items()}
        self.on_change = []                   # called after every change (e.g. fishid catalog)

    def run(self, args, stdin=None):
        """Run `librefish -p DB --json ARGS`; returns its JSON answer.

        Raises UserError with the CLI's own message when it reports an error."""
        cmd = [self.librefish, "-p", self.db, "--json"] + args
        try:
            r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            raise UserError("librefish took too long and was stopped.", 500)
        out = (r.stdout or "").strip() or (r.stderr or "").strip()
        try:
            answer = json.loads(out) if out else {}
        except ValueError:
            answer = {"error": {"message": out[:500] or f"librefish failed (exit {r.returncode})"}}
        if r.returncode != 0 or (isinstance(answer, dict) and "error" in answer):
            err = answer.get("error", {}) if isinstance(answer, dict) else {}
            msg = err.get("message") or f"librefish failed (exit {r.returncode})"
            raise UserError(msg[:1].upper() + msg[1:], 409 if err.get("code") == "duplicate" else 400)
        return answer

    def entry_id(self, table, name):
        """The id of the entry called name, or None. Changes go by id, so a
        name that starts with "-" can never be read as an option."""
        dbt, col = NAME_COLUMN[table]
        con = sqlite3.connect(f"file:{self.db}?mode=ro", uri=True)
        try:
            row = con.execute(f"SELECT id FROM {dbt} WHERE {col} = ?", (name,)).fetchone()
        finally:
            con.close()
        return str(row[0]) if row else None

    def rebuild(self):
        """Build the site into a new folder, then swap it in."""
        new = self.out.with_name(self.out.name + ".new")
        old = self.out.with_name(self.out.name + ".old")
        build.build_site(self.db, new)
        shutil.rmtree(old, ignore_errors=True)
        if self.out.exists():
            self.out.rename(old)
        new.rename(self.out)
        shutil.rmtree(old, ignore_errors=True)
        for hook in self.on_change:
            hook()

    # ---------- the API's three operations ----------
    def export(self, table, name):
        check_table(table)
        eid = self.entry_id(table, name)
        if not eid:
            raise UserError(f"No {table} called {name!r}.", 404)
        entry = self.run([table, "export", eid])
        # The form only needs to know an image is there, not its bytes.
        for key in IMAGE_FIELDS:
            if isinstance(entry.get(key), dict):
                entry[key] = {k: v for k, v in entry[key].items() if k != "base64"}
        if isinstance(entry.get("photos"), list):
            entry["photos"] = len(entry["photos"])
        return entry

    def save(self, table, original, data, images):
        """Add a new entry (original empty) or change one (original = its
        current name). data holds only the fields to set; null clears one."""
        check_table(table)
        if data is None:
            data = {}
        if not isinstance(data, dict) or (images is not None and not isinstance(images, dict)):
            raise UserError("Send data (and images) as JSON objects.")
        if not data and not images:
            raise UserError("Nothing to save.")
        unknown = sorted(k for k in data if k not in self.fields[table] or k in NOT_EDITABLE or k in IMAGE_FIELDS)
        if unknown:
            raise UserError("Unknown field(s) for " + table + ": " + ", ".join(unknown))
        with self.lock, tempfile.TemporaryDirectory(prefix="librefish-") as tmp:
            for key, img in (images or {}).items():
                if key not in IMAGE_FIELDS or key not in self.fields[table]:
                    raise UserError(f"{table} has no image field {key!r}.")
                data[key] = None if img is None else write_image(img, Path(tmp) / key)
            path = Path(tmp) / "entry.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            if original:
                eid = self.entry_id(table, original)
                if not eid:
                    raise UserError(f"No {table} called {original!r} (was it renamed or deleted?).", 404)
                answer = self.run([table, "modify", eid, "--from", str(path)])
            else:
                answer = self.run([table, "import", str(path)])
                if answer.get("result") == "unchanged":
                    raise UserError("That entry is already in the database, exactly as given.", 409)
            self.rebuild()
        name = data.get(NAME_COLUMN[table][1]) or original
        return {"result": answer.get("result", "saved"), "table": table, "name": name,
                "url": build.entry_url(table, name)}

    def delete(self, table, name):
        check_table(table)
        with self.lock:
            eid = self.entry_id(table, name)
            if not eid:
                raise UserError(f"No {table} called {name!r}.", 404)
            self.run(["--force", table, "delete", eid])   # --force: JSON mode never asks
            self.rebuild()
        return {"result": "deleted", "table": table, "name": name}


def check_table(table):
    if table not in NAME_COLUMN:
        raise UserError("table must be one of: " + ", ".join(NAME_COLUMN))


def write_image(img, stem):
    """Save an uploaded image ({"name", "data": base64}) for librefish to read."""
    if not isinstance(img, dict) or not isinstance(img.get("data"), str):
        raise UserError("An image must be sent as {name, data (base64)}.")
    try:
        raw = base64.b64decode(img["data"], validate=True)
    except ValueError:
        raise UserError("An image was not valid base64.")
    if len(raw) > MAX_IMAGE_BYTES:
        raise UserError("An image is too large (12 MB at most).", 413)
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        ext = ".png"
    elif raw[:3] == b"\xff\xd8\xff":
        ext = ".jpg"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        ext = ".webp"
    else:
        raise UserError("Images must be PNG, JPEG or WebP.", 415)
    path = stem.with_suffix(ext)
    path.write_bytes(raw)
    return str(path)


# ---------------------------------------------------------------- HTTP

class Handler(SimpleHTTPRequestHandler):
    app = None                                       # set in main()

    def log_message(self, fmt, *args):               # quieter: only errors and changes
        if self.app["verbose"]:
            super().log_message(fmt, *args)

    # ---------- safety: this server is for its own pages only ----------
    def host_ok(self):
        """The Host header must name this machine by address (or localhost).
        A web page on another site that points a made-up domain at
        127.0.0.1 (DNS rebinding) is refused, so it cannot read or change
        your database."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if host == "localhost":
            return True
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return False
        return ip.is_loopback or self.app["lan"]

    def origin_ok(self):
        """A change must come from this server's own pages. Browsers send
        Origin with every POST; another site's is refused."""
        origin = self.headers.get("Origin")
        return origin is None or origin == "http://" + (self.headers.get("Host") or "")

    def send_json(self, status, obj):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        super().end_headers()

    def read_json(self):
        if not self.headers.get("Content-Type", "").startswith("application/json"):
            raise UserError("Send JSON (Content-Type: application/json).", 415)
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0:
            raise UserError("Nothing received.")
        if length > MAX_JSON_BYTES:
            raise UserError("That is too large to save (32 MB at most).", 413)
        try:
            return json.loads(self.rfile.read(length))
        except ValueError:
            raise UserError("That was not valid JSON.")

    def do_GET(self):
        if not self.host_ok():
            return self.send_json(403, {"error": "Use this server's own address (e.g. http://127.0.0.1:8000)."})
        url = urlsplit(self.path)
        if url.path == "/api/status":
            ident = self.app["identify"]
            return self.send_json(200, {"edit": self.app["edit"], "identify": bool(ident),
                                        "identify_why": self.app["identify_why"],
                                        "database": os.path.basename(self.app["library"].db)})
        if url.path == "/api/entry":
            q = parse_qs(url.query)
            try:
                return self.send_json(200, self.app["library"].export(
                    q.get("table", [""])[0], q.get("name", [""])[0]))
            except UserError as err:
                return self.send_json(err.status, {"error": str(err)})
        if url.path == "/api/identify":
            ident = self.app["identify"]
            if not ident:
                return self.send_json(503, {"enabled": False, "error": self.app["identify_why"]})
            lim = ident["limiter"]
            return self.send_json(200, {"enabled": True, "per_day": lim.per_day,
                                        "remaining": lim.remaining(self.client_address[0]),
                                        "provider": ident["provider"].name})
        if url.path.startswith("/api/"):
            return self.send_json(404, {"error": "Not found."})
        return super().do_GET()

    def do_POST(self):
        if not self.host_ok() or not self.origin_ok():
            return self.send_json(403, {"error": "Changes are only accepted from this server's own pages."})
        path = urlsplit(self.path).path
        if path == "/api/identify":
            return self.identify()
        if path not in ("/api/entry", "/api/delete"):
            return self.send_json(404, {"error": "Not found."})
        if not self.app["edit"]:
            return self.send_json(403, {"error": self.app["edit_why"]})
        lib = self.app["library"]
        try:
            req = self.read_json()
            if not isinstance(req, dict):
                raise UserError("Send a JSON object.")
            if path == "/api/entry":
                out = lib.save(req.get("table", ""), str(req.get("original") or ""),
                               req.get("data"), req.get("images"))
            else:
                out = lib.delete(req.get("table", ""), str(req.get("name") or ""))
        except UserError as err:
            return self.send_json(err.status, {"error": str(err)})
        except Exception as err:                        # never show internals on the page
            self.log_error("change failed: %r", err)
            return self.send_json(500, {"error": "Something went wrong; see the server's terminal."})
        print(f"{out['result']}: {out['table']} {out['name']!r}", flush=True)
        return self.send_json(200, out)

    def identify(self):
        ident = self.app["identify"]
        if not ident:
            return self.send_json(503, {"error": self.app["identify_why"]})
        fishid = ident["module"]
        if not self.headers.get("Content-Type", "").startswith("image/"):
            return self.send_json(415, {"error": "Send the photo itself as the request body."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0:
            return self.send_json(400, {"error": "No image received."})
        if length > fishid.MAX_UPLOAD_BYTES:
            return self.send_json(413, {"error": "That image is too large (8 MB at most)."})
        data = self.rfile.read(length)
        try:
            out = fishid.identify(self.client_address[0], data, ident["provider"],
                                  ident["catalog"], ident["limiter"])
        except fishid.IdentifyError as err:
            return self.send_json(err.status, {"error": str(err)})
        except Exception as err:
            self.log_error("identify failed: %r", err)
            return self.send_json(500, {"error": "Something went wrong. Please try again."})
        return self.send_json(200, out)


# ---------------------------------------------------------------- start-up

def find_librefish(given):
    path = given or shutil.which("librefish")
    if not path or not os.access(path, os.X_OK):
        sys.exit("server.py: the librefish program was not found. Install librefish-utils "
                 "(make && sudo make install), or pass --librefish PATH.")
    return path


def setup_identify(a, library):
    """(settings, None) when "What fish is this?" can run, else (None, why)."""
    if a.identify == "off":
        return None, "Identification is switched off (--identify off)."
    try:
        import fishid
    except ImportError as err:
        return None, f"Identification needs Pillow (pip install pillow): {err.name} is missing."
    if a.identify == "mock":
        provider = fishid.MockProvider()
    else:
        try:
            provider = fishid.ClaudeProvider(model=a.model, effort=a.effort)
        except ImportError:
            return None, "Identification needs the anthropic package: pip install anthropic"
        except Exception as err:                    # e.g. no credentials at all
            return None, f"Identification is not set up: {err}"
    ident = {"module": fishid, "provider": provider, "catalog": fishid.load_catalog(library.db),
             "limiter": fishid.RateLimiter(a.per_day, a.counts, None)}

    def reload():                                   # new or renamed fish after a change
        ident["catalog"] = fishid.load_catalog(library.db)
        if hasattr(provider, "_system"):
            provider._system = None
    library.on_change.append(reload)
    return ident, ""


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", default=os.environ.get("LIBREFISH_DB_PATH", ""),
                    help="your LibreFish database file (default: $LIBREFISH_DB_PATH)")
    ap.add_argument("--init", action="store_true", help="create the database first if it does not exist")
    ap.add_argument("--out", default=str(HERE / "build"), help="where the pages are built (default: build/)")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--bind", default="127.0.0.1",
                    help="address to listen on; 0.0.0.0 lets phones on your network in (browse only "
                         "unless --lan-edits)")
    ap.add_argument("--read-only", action="store_true", help="browse only: no adding, editing or deleting")
    ap.add_argument("--lan-edits", action="store_true",
                    help="with --bind 0.0.0.0: let other devices on your network change the database too")
    ap.add_argument("--librefish", default="", help="the librefish program (default: from PATH)")
    ap.add_argument("--identify", choices=["claude", "mock", "off"], default="claude",
                    help='"What fish is this?": claude (needs an API key), mock (fixed answer, for '
                         "testing), off")
    ap.add_argument("--model", default="claude-opus-5-5")
    ap.add_argument("--effort", default="medium", choices=["low", "medium", "high"])
    ap.add_argument("--per-day", type=int, default=50, help="identifications per device per day (cost cap)")
    ap.add_argument("--counts", default=str(HERE / "fishid_counts.json"),
                    help="where the daily identification counts are kept")
    ap.add_argument("--verbose", action="store_true", help="log every request")
    a = ap.parse_args()

    if not a.db:
        sys.exit("server.py: which database? --db PATH (or set LIBREFISH_DB_PATH); "
                 "add --init to create a new one")
    librefish = find_librefish(a.librefish)
    if not os.path.isfile(a.db):
        if not a.init:
            sys.exit(f"server.py: {a.db} does not exist. Add --init to create it.")
        Path(a.db).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([librefish, "-p", a.db, "init"], stdin=subprocess.DEVNULL,
                           capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit(f"server.py: librefish init failed: {(r.stderr or r.stdout).strip()}")
        print(f"created a new, empty database: {a.db}")

    library = Library(a.db, a.out, librefish)
    print("building the pages...", flush=True)
    library.rebuild()

    loopback = a.bind in ("127.0.0.1", "localhost", "::1")
    edit, edit_why = True, ""
    if a.read_only:
        edit, edit_why = False, "This server was started with --read-only."
    elif not loopback and not a.lan_edits:
        edit, edit_why = False, ("Editing is off for other devices (server.py --bind without --lan-edits); "
                                 "edit on the computer that runs the server.")
    ident, why = setup_identify(a, library)
    Handler.app = {"library": library, "edit": edit, "edit_why": edit_why, "identify": ident,
                   "identify_why": why, "lan": not loopback, "verbose": a.verbose}
    handler = functools.partial(Handler, directory=str(library.out))
    srv = ThreadingHTTPServer((a.bind, a.port), handler)
    host = "127.0.0.1" if a.bind in ("0.0.0.0", "::") else a.bind
    print(f"LibreFish web UI: http://{host}:{a.port}/   database: {a.db}\n"
          f"  editing: {'on' if edit else 'off'}   what fish is this?: "
          f"{ident['provider'].name if ident else 'off (' + why + ')'}\n"
          "  stop with Ctrl+C", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
