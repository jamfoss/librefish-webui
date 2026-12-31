# librefish-webui

![Title Logo Full](examples/LibreFish_title_full.png)

A web interface for self-hosting a [LibreFish](https://librefish.org) database.

Browse and search fish, families, genera, baits, lures and rods, see maps of where each fish lives, add and edit entries, and name a fish from a photo. It runs on your own computer, next to the [librefish](https://github.com/jamfoss/librefish-utils) command-line tool.

- Full documentation: <https://librefish.org/docs/>
- The same guide ([docs/USAGE.md](docs/USAGE.md)), this README and the `librefish` manual pages are built into the pages under **Docs**, so they work offline for casual viewing.

![Demo](examples/home_page.png)

## Table Of Contents (TOC)

- [Installing](#installing)
  - [What you need](#what-you-need)
  - [The easy way: setup.sh](#the-easy-way-setupsh)
  - [By hand](#by-hand)
- [First run](#first-run)
- [Using it](#using-it)
- ["What fish is this?": setting up an API key](#what-fish-is-this-setting-up-an-api-key)
- [Server options](#server-options)
- [Updating and uninstalling](#updating-and-uninstalling)
- [Troubleshooting](#troubleshooting)
- [How it works](#how-it-works)
  - [Safety and Security](#safety-and-security)
- [Tests](#tests)
- [License](#license)
- [See Also](#see-also)

## Installing

### What you need

| | Needed for | Notes |
|---|---|---|
| **librefish** (from librefish-utils) | everything | the only program that writes to a LibreFish database; built from source |
| **git, make, a C compiler** | building librefish | gcc or clang |
| **python3** 3.8+ with `venv` | the web UI | standard library only for the basics |
| Pillow | optional: smaller images, "What fish is this?" | installed into `.venv/` by `setup.sh` |
| anthropic | optional: "What fish is this?" | `setup.sh --identify` |
| pandoc | optional: nicer Docs pages | |
| yq ([mikefarah's](https://github.com/mikefarah/yq)) | optional: keeps the form's field list in step with your librefish version | without it the included `fields.json` is used |

Tested on Linux (Fedora). Other Linux distributions and macOS should work with the same steps; Windows: prefer using WSL.

### The easy way: setup.sh

```bash
git clone https://github.com/jamfoss/librefish-webui
cd librefish-webui
./setup.sh --db ~/fishing/fish.db
```

The script tells you what it is doing at each step:

1. checks for git, make, a C compiler and python3, and offers to install
   what is missing with your package manager (dnf, apt, pacman, zypper or
   Homebrew; it shows the exact command and asks before using sudo);
2. downloads librefish-utils into `~/.local/src/librefish-utils`, builds
   it and installs `librefish` into `~/.local/bin` (no sudo);
3. makes a Python environment in `.venv/` with Pillow;
4. creates an empty database at the path you gave with `--db`.

At the end, it prints the exact command to start the web UI. Useful options (`./setup.sh --help` lists them all):

| Option | |
|---|---|
| `--db PATH` | create an empty database there (an existing file is kept) |
| `--identify` | also install the anthropic package for "What fish is this?" |
| `--system` | install librefish into `/usr/local` with sudo instead of `~/.local` |
| `--prefix DIR` | install librefish somewhere else |
| `--no-deps` | skip the system package check |
| `-y` | answer yes to every question |

 - Running it again is safe: it updates librefish-utils, rebuilds it and keeps your database.

> [!TIP]
> If `~/.local/bin` is not on your PATH yet, the script says so and shows the line to add to `~/.bashrc`. Until then, start the server with `--librefish ~/.local/bin/librefish`.

### By hand

1. **System packages.**

| System | Command |
|---|---|
| Fedora, RHEL, Rocky | `sudo dnf install git make gcc python3 pandoc yq` |
| Debian, Ubuntu | `sudo apt install git make gcc python3 python3-venv pandoc` |
| Arch | `sudo pacman -S git make gcc python pandoc-cli go-yq` |
| openSUSE | `sudo zypper install git make gcc python3 pandoc` |
| macOS | `xcode-select --install`, then `brew install git make python pandoc yq` |

> [!NOTE]
> pandoc and yq are optional. On Debian and Ubuntu the `yq` package is a different program; get mikefarah's yq from its releases page if you want it.

2. **librefish-utils.**

```bash
git clone https://github.com/jamfoss/librefish-utils
cd librefish-utils
make
make install PREFIX=~/.local      # or: sudo make install  (into /usr/local)
librefish --version
```

 - `make install` also installs `librefish-yaml`, `librefish-img`, the manual pages and shell completions. See the librefish-utils README for more.

3. **The web UI.**

```bash
git clone https://github.com/jamfoss/librefish-webui
cd librefish-webui
python3 -m venv .venv
.venv/bin/pip install pillow            # add anthropic for "What fish is this?"
```

> [!NOTE]
> Pillow is optional. Without `.venv` you can also run everything with the system `python3`.

## First run

```bash
cd librefish-webui
.venv/bin/python server.py --db ~/fishing/fish.db --init
```

`--init` creates the database if it does not exist yet (leave it out afterwards). Open <http://127.0.0.1:8000> in your browser. Leave the terminal open while you use it; stop the server with `Ctrl+C`.

To save typing, set the database path once; the `librefish` command reads the same variable:

```bash
export LIBREFISH_DB_PATH=~/fishing/fish.db
.venv/bin/python server.py
```

> [!TIP]
> If you already have a LibreFish database (for example one built from the data repository with `librefish-yaml build`), point `--db` at it.

![Demo 2](examples/fish_page.png)

## Using it

**Browsing and searching.** The menu leads to every fish, family, bait, lure and rod. The search box matches plain words anywhere in a name, in any case (`bass`). A pattern with `*` or `?` matches whole names (`Lepomis*`), like `librefish search`.
  - Each fish page shows its sizes, habits, the baits, lures and rods that work for it, similar species and a map of where it lives. The units button switches between metric, imperial and both; the moon/sun button switches dark and light.

**Adding.** "Add" in the menu: pick what to add (fish, bait, lure, rod setup, family or genus), fill in what you know and press Save. Only the fields marked * are needed.
  - Add baits, lures and rods first: a fish links to them by name, and the form lists the ones in your database. Families and genera are created for you when a fish names them.

**Editing and deleting.** "Edit this entry" at the bottom of any page. Only the fields you change are saved; emptying a field clears it. Images (thumbnail, main photo) can be uploaded or removed. "Delete" asks first.

> [!NOTE]
> Every save goes through `librefish`, which checks it with the same rules as on the command line. If something is wrong (a value out of range, a name that already exists), its message is shown and nothing is saved. The pages rebuild in about a second.

**Managing the database.** It is one file: copy it to back it up. With
the command-line tool:

```bash
librefish -p FILE check                 # problems and missing information
librefish -p FILE export > backup.json  # everything as one JSON bundle
librefish -p FILE import backup.json    # load a bundle
librefish -p FILE meta                  # counts, size, schema version
man librefish                           # the full manual
```

**Without the server.** `python3 build.py --db FILE` writes the pages into `build/`. Open `build/index.html` straight from the folder (offline, from a USB stick). Searching and browsing work; adding and editing, maps and "What fish is this?" need `server.py`.

**From a phone.** `server.py --db FILE --bind 0.0.0.0`, then open `http://<this computer's address>:8000` on the phone (same network). Other devices can browse but not change anything unless you add `--lan-edits`.

![Demo 3](examples/lures_page.png)

## "What fish is this?": setting up an API key

Identification sends the photo to an AI service (as of now, Claude by Anthropic) and matches the answer to your database. It needs Pillow and the anthropic package (`./setup.sh --identify`, or `.venv/bin/pip install pillow anthropic`) and an Anthropic account.

**Option 1, sign in (no key to copy):** install Anthropic's `ant` command line tool (<https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart>),
then

```bash
ant auth login
```

It opens your browser; sign in to the Claude Console (a separate account from claude.ai) and pick a workspace. The web UI picks the sign-in up by itself.

**Option 2, an API key:** create one at <https://platform.claude.com> (Settings, API keys), keep it in a file only you can read, and load it before starting the server:

```bash
printf 'export ANTHROPIC_API_KEY=%s\n' 'sk-ant-...' > ~/.config/librefish-key.sh
chmod 600 ~/.config/librefish-key.sh
. ~/.config/librefish-key.sh
.venv/bin/python server.py --db ~/fishing/fish.db
```

The key stays in the server process on your computer. It is never written into the pages or sent to the browser; never put it in this repository.

Each identification is a paid request on your Anthropic account. `--per-day N` caps how many each device may make per day (default 50). Photos are shrunk and their location data removed before they are sent.

To try the page without an account or cost:
```bash
server.py --db FILE --identify mock
```

  - More in [docs/USAGE.md](docs/USAGE.md#what-fish-is-this).

## Server options

```bash
.venv/bin/python server.py --help
```

| Option | What it does |
|---|---|
| `--db FILE` | the database (default `$LIBREFISH_DB_PATH`) |
| `--init` | create the database if it does not exist |
| `--port N` | port (default 8000) |
| `--bind ADDR` | listen address (default 127.0.0.1: this computer only) |
| `--read-only` | browse only: no adding or editing |
| `--lan-edits` | with `--bind 0.0.0.0`: other devices may edit too |
| `--librefish PATH` | the `librefish` program, if it is not on PATH |
| `--identify claude\|mock\|off` | "What fish is this?" (default claude) |
| `--per-day N` | identifications per device per day (default 50) |
| `--out DIR` | where the pages are built (default `build/`) |

## Updating and uninstalling

**Update:** `git pull` in this folder, then `./setup.sh` again (it updates and rebuilds librefish-utils too). Your database is never touched by an update.

**Uninstall:**
```bash
make -C ~/.local/src/librefish-utils uninstall PREFIX=~/.local
```

**Or:**
```bash
sudo make uninstall      # for a `--system` install
```

then delete this folder and `~/.local/src/librefish-utils`. Your database is wherever you put it and is not automatically backed-up; delete it only if you mean to.

## Troubleshooting

| Problem | Fix |
|---|---|
| `librefish not found` when starting | add `--librefish ~/.local/bin/librefish`, or put `~/.local/bin` on your PATH |
| The pages open but Save is greyed out | the pages were opened from a folder (`file://`) or with `--read-only`: start `server.py` and use its address |
| "Address already in use" | another program has port 8000: `--port 8001` |
| "What fish is this?" says it is off | install Pillow and anthropic into `.venv`, then sign in or set the key (above) |
| A save is refused | read the message: it comes from `librefish`, which explains the rule |
| The phone cannot connect | start with `--bind 0.0.0.0` and allow the port in your firewall (Fedora: `sudo firewall-cmd --add-port=8000/tcp`) |

## How it works

| File | What it does |
|---|---|
| `setup.sh` | installs librefish-utils and the Python packages |
| `build.py` | reads the database (read-only) and writes the pages into `build/` |
| `server.py` | builds the pages, serves them, and handles adding, editing, deleting and "What fish is this?" |
| `fishid.py` | "What fish is this?": checks and shrinks the photo, asks the AI service, counts per-day use |
| `static/` | the stylesheet and script (plain CSS and JavaScript; Leaflet for maps) |
| `fields.json` | every table's fields and rules, from `librefish-yaml template` |
| `static/brand/` | the drawn title, stacked title and fish logo (made by `tools/make_brand.py` from the art files) |
| `docsite.py`, `docs/` | the Docs pages: `docs/index.md` (the landing page), `docs/USAGE.md` (the guide), and copies of the librefish manual pages and READMEs in `docs/cli/` and `docs/webui/` |
| `update-docs.sh` | refreshes those copies from librefish-utils (setup.sh runs it) |
| `tests/test_server.py` | an end-to-end test of the server on a fresh database |

> [!NOTE]
> **Only `librefish` writes to the database.** A saved form goes to `librefish` as JSON, its own import format (`librefish TABLE import FILE` for a new entry, `librefish TABLE modify ID --from FILE` with only the changed fields), so every value is checked by the same code as on the command line. Then the pages are rebuilt; converted images are cached in `.cache/`.

### Safety and Security

**Safety.** The server listens on 127.0.0.1 (this computer) by default. It accepts changes only from its own pages: JSON requests from its own address. Other web sites and DNS-rebinding tricks are refused. With `--bind 0.0.0.0` other devices on your network can browse; they can edit only with `--lan-edits`. There are no user accounts, so do not put it on the open internet.

## Tests

```bash
.venv/bin/python tests/test_server.py   # needs librefish on PATH, or LIBREFISH=path
```

## License

The code and functional components are under the Apache License 2.0: see [LICENSE](LICENSE) and [NOTICE](NOTICE).

> [!IMPORTANT]
> **The LibreFish logo and titles (`static/brand/`) are not**: they belong to the LibreFish project (librefish.org) and are excluded from the Apache license (see NOTICE). If you redistribute a modified version, remove or replace them; the pages fall back to a plain title without them. Your database and what you write in it are yours, and this *only* applies to the logos and LibreFish branding. Map tiles © OpenStreetMap contributors; maps drawn with [Leaflet](https://leafletjs.com) (BSD-2-Clause, `static/vendor/leaflet/LICENSE`).

## See Also

- [LibreFish](https://librefish.org): The LibreFish website, a free resource for browsing the curated LibreFish database of fishing and angling information.
- [librefish-utils](https://github.com/jamfoss/librefish-utils): A collection of utilities for building, managing and interacting with a LibreFish database.

---

<p align="center">
    <img src="examples/LibreFish_title_small.png" alt="Title Logo Compact" width="150">
</p>
