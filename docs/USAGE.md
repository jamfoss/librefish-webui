# Using the LibreFish web UI

The web UI is a set of pages built from **your own LibreFish database
file**: search, every fish, family, genus, bait, lure and rod, with maps
of where each fish lives. You can add and change entries from the pages,
and name a fish from a photo. It runs on your own computer; nothing is
sent anywhere except map tiles (OpenStreetMap, when you press "Show map")
and the photos you choose to identify (to the AI service).

The full documentation, for the web UI and the `librefish` command-line
tools, is online at <https://librefish.org/docs/>.

## What you need

`./setup.sh` in the web UI folder installs all of this for you (it asks
before installing system packages); README.md has the step-by-step guide.

- **librefish-utils**: the `librefish` program. It is the only thing that
  writes to a LibreFish database; the web UI hands every change to it.
  Build and install it from its repository:
  `make && sudo make install`.
- **python3** (3.8 or newer).
- Optional: **Pillow** (`pip install pillow`) for smaller image files and
  for "What fish is this?"; **pandoc** for a nicer version of this help
  page; **anthropic** (`pip install anthropic`) for "What fish is this?".

## Setting up a database the first time

Create a new, empty database and start the web UI in one step:

    python3 server.py --db ~/fishing/librefish.db --init

Then open <http://127.0.0.1:8000> in your browser. Leave the terminal
open while you use it; stop the server with Ctrl+C.

You can also create the database with the command-line tool first:

    librefish -p ~/fishing/librefish.db init

To save typing, set the path once (the `librefish` command reads the same
variable):

    export LIBREFISH_DB_PATH=~/fishing/librefish.db
    python3 server.py

## Adding and changing entries

- **Add**: "Add" in the menu. Pick what to add (fish, bait, lure, rod
  setup, family or genus), fill in what you know, and press Save. Only the
  fields marked * are required.
- **Edit**: "Edit this entry" at the bottom of any page. Only the fields
  you change are saved; emptying a field clears it.
- **Delete**: open the entry's edit page and press "Delete".

Good to know:

- Add baits, lures and rods first: a fish links to them by name, and the
  form lists the ones already in the database.
- A fish's family and genus are created automatically when they are new.
- Measurements are metric: cm, kg, °C, meters, km/h. The pages show them
  in metric, imperial or both (the button in the header).
- Map areas: one per line, `latitude, longitude, radius in meters,
  country, label`, for example
  `40.29, -76.67, 3000, US, Swatara Creek (PA)`.
- Images: a thumbnail (lists and cards) and a main photo, PNG, JPEG or
  WebP. More photos per entry: use the command line for now.
- Every save is checked by `librefish` with the same rules as on the
  command line. If something is wrong, the page shows its message and
  nothing is saved.
- After a save the pages are rebuilt (a few seconds for a large database).

## Managing the database

The database is one file: copy it to back it up. With the command-line
tools you can also:

    librefish -p FILE check                 # problems and missing information
    librefish -p FILE export > backup.json  # everything as one JSON bundle
    librefish -p FILE import backup.json    # load a bundle (new entries are added)
    librefish -p FILE meta                  # counts, size, schema version
    man librefish                           # the full manual

## Browsing without the server

    python3 build.py --db FILE

writes the pages into `build/`; open `build/index.html` straight from the
folder (works offline, also on a USB stick). Searching and browsing work;
adding, editing, maps and "What fish is this?" need `server.py`.

## Using it from a phone

    python3 server.py --db FILE --bind 0.0.0.0

and open `http://<this computer's address>:8000` on the phone (same
network). Other devices can browse but not change anything; add
`--lan-edits` to let them edit too (anyone on your network could then
change the database).

## What fish is this?

Choose or take a photo; an AI model names the species and links to its
entry in your database. It needs an account with an AI service and its
API key. The key stays on your computer, in the server: it is never put
in the pages or sent to the browser.

**Claude (Anthropic), the built-in service:**

1. `pip install anthropic pillow`
2. Sign in, either way:
   - `ant auth login` (Anthropic's command-line tool; signs in through the
     browser, no key to copy), or
   - create an API key in the Anthropic Console
     (<https://platform.claude.com>) and set it in the terminal that starts
     the server:

         export ANTHROPIC_API_KEY=sk-ant-...
         python3 server.py --db FILE

   To keep the key out of your shell history, put the `export` line in a
   file only you can read (`chmod 600`) and `source` it.
3. Open "What fish?" in the menu. The page says how many identifications
   are left today.

Options: `--per-day N` (identifications per device per day, default 50: a
cost cap), `--model`, `--effort low|medium|high`, `--identify off`, and
`--identify mock` (a fixed answer, no key, no cost: for trying the page).

Every identification is a paid request to the AI service, billed to your
account. Photos are shrunk and their location data removed before they are
sent, and they are not stored. AI answers can be wrong: check the entry's
features before you rely on one, and always check local fishing rules.

Other AI services can be added in `fishid.py` (a `Provider` class).

## Server options

    python3 server.py --help

| Option | What it does |
|---|---|
| `--db FILE` | the database (or `$LIBREFISH_DB_PATH`) |
| `--init` | create the database if it does not exist |
| `--port N` | port (default 8000) |
| `--bind ADDR` | listen address (default 127.0.0.1: this computer only) |
| `--read-only` | browse only |
| `--lan-edits` | with `--bind 0.0.0.0`: other devices may edit too |
| `--librefish PATH` | the `librefish` program, if it is not on PATH |
| `--identify claude\|mock\|off` | "What fish is this?" |

## Safety and licensing

Fishing can be dangerous, and rules differ by place: check local
regulations before you keep a fish. The web UI is open source (Apache
License 2.0, see LICENSE and NOTICE). Your database and what you write in
it are yours. Map tiles © OpenStreetMap contributors (ODbL); maps drawn
with Leaflet (BSD-2-Clause).
