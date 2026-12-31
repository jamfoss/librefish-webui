#!/bin/sh
# setup.sh: install everything the LibreFish web UI needs, in one go.
#
#   ./setup.sh                 install for your user (no sudo except for
#                              system packages, which it asks about first)
#   ./setup.sh --help          all options
#
# What it does, in order (each step says what it is doing):
#   1. checks for git, make, a C compiler and python3, and offers to
#      install the missing ones with your system's package manager
#   2. downloads librefish-utils (the `librefish` program, the only thing
#      that writes to a LibreFish database), builds it and installs it,
#      by default into ~/.local (no sudo)
#   3. makes a Python environment in .venv/ with Pillow (smaller images)
#      and, with --identify, the anthropic package ("What fish is this?")
#   4. optionally creates your database (--db PATH)
# Running it again is safe: it updates and rebuilds what is there.
set -eu

UTILS_REPO=https://github.com/jamfoss/librefish-utils
HERE=$(cd "$(dirname "$0")" && pwd)
PREFIX=$HOME/.local
UTILS_DIR=$HOME/.local/src/librefish-utils
SYSTEM=0 DEPS=1 YES=0 IDENTIFY=0 DB=

usage() {
    cat <<USAGE
Usage: ./setup.sh [options]

  --db PATH          also create a new, empty database at PATH (kept if
                     it already exists)
  --identify         also install the anthropic package for
                     "What fish is this?" (you still need an API key or
                     'ant auth login': see README.md)
  --prefix DIR       where to install librefish (default ~/.local, so
                     the program goes in ~/.local/bin)
  --system           install librefish into /usr/local with sudo
  --utils-dir DIR    where to keep the librefish-utils source
                     (default ~/.local/src/librefish-utils)
  --utils-repo URL   clone librefish-utils from here (a URL or a local
                     path; default $UTILS_REPO)
  --no-deps          do not check or install system packages
  -y, --yes          answer yes to every question
  -h, --help         this help
USAGE
}

while [ $# -gt 0 ]; do
    case $1 in
        --db) DB=$2; shift ;;
        --db=*) DB=${1#*=} ;;
        --identify) IDENTIFY=1 ;;
        --prefix) PREFIX=$2; shift ;;
        --prefix=*) PREFIX=${1#*=} ;;
        --system) SYSTEM=1; PREFIX=/usr/local ;;
        --utils-dir) UTILS_DIR=$2; shift ;;
        --utils-dir=*) UTILS_DIR=${1#*=} ;;
        --utils-repo) UTILS_REPO=$2; shift ;;
        --utils-repo=*) UTILS_REPO=${1#*=} ;;
        --no-deps) DEPS=0 ;;
        -y|--yes) YES=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "setup.sh: unknown option: $1 (try --help)" >&2; exit 2 ;;
    esac
    shift
done

step() { printf '\n==> %s\n' "$*"; }
note() { printf '    %s\n' "$*"; }
die()  { printf 'setup.sh: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }
ask() {                                   # ask "question" -> 0 for yes
    [ "$YES" = 1 ] && return 0
    printf '%s [y/N] ' "$1"
    read -r answer || return 1
    case $answer in [yY]*) return 0 ;; *) return 1 ;; esac
}

# ---- 1. system packages ----------------------------------------------------
step "1/4 Checking the tools needed to build librefish"
missing=
have git || missing="$missing git"
have make || missing="$missing make"
have cc || have gcc || have clang || missing="$missing compiler"
have python3 || missing="$missing python3"
if have python3 && ! python3 -c "import venv, ensurepip" >/dev/null 2>&1; then
    missing="$missing python3-venv"
fi
optional=
have pandoc || optional="$optional pandoc"
have yq || optional="$optional yq"

if [ -z "$missing" ]; then
    note "all present: git, make, a C compiler, python3"
else
    note "missing:$missing"
fi
[ -n "$optional" ] && note "optional, not installed:$optional (pandoc: a nicer Help page; yq: keeps the form's field list current)"

if [ -n "$missing$optional" ] && [ "$DEPS" = 1 ]; then
    # one install command per package manager; optional packages are added
    # only where the package is the right one (yq must be mikefarah's yq)
    if have dnf; then
        cmd="sudo dnf install -y git make gcc python3 pandoc yq"
    elif have apt-get; then
        cmd="sudo apt-get install -y git make gcc python3 python3-venv pandoc"
    elif have pacman; then
        cmd="sudo pacman -S --needed git make gcc python pandoc-cli go-yq"
    elif have zypper; then
        cmd="sudo zypper install -y git make gcc python3 pandoc"
    elif have brew; then
        cmd="brew install git make python pandoc yq"
        have cc || note "on macOS, first install the compiler: xcode-select --install"
    else
        cmd=
    fi
    if [ -z "$cmd" ]; then
        [ -n "$missing" ] && die "no known package manager: install$missing yourself, then run this again"
    elif ask "    Install them now with: $cmd ?"; then
        $cmd
    elif [ -n "$missing" ]; then
        die "these are needed:$missing  (install them, or run: $cmd)"
    fi
elif [ -n "$missing" ]; then
    die "these are needed:$missing"
fi

# ---- 2. librefish-utils ------------------------------------------------------
step "2/4 Getting and building librefish-utils"
if [ -d "$UTILS_DIR/.git" ]; then
    note "updating $UTILS_DIR"
    git -C "$UTILS_DIR" pull --ff-only || note "could not update (local changes?); building what is there"
else
    note "downloading $UTILS_REPO into $UTILS_DIR"
    mkdir -p "$(dirname "$UTILS_DIR")"
    git clone --depth 1 "$UTILS_REPO" "$UTILS_DIR"
fi
# the Makefile uses `cc`; when only gcc or clang exists, name it
CC=cc
have cc || { have gcc && CC=gcc; } || CC=clang
export CC
note "building with $CC (the first build compiles SQLite: about a minute)"
make -C "$UTILS_DIR" >/dev/null

if [ "$SYSTEM" = 1 ]; then
    note "installing into /usr/local (sudo)"
    sudo make -C "$UTILS_DIR" install >/dev/null
else
    note "installing into $PREFIX"
    make -C "$UTILS_DIR" install PREFIX="$PREFIX" >/dev/null
fi
LIBREFISH=$PREFIX/bin/librefish
[ -x "$LIBREFISH" ] || die "librefish was not installed at $LIBREFISH"
note "installed: $LIBREFISH ($("$LIBREFISH" --version 2>/dev/null || echo '?'))"

# the Docs pages: refresh the librefish manual pages from this version
"$HERE/update-docs.sh" "$UTILS_DIR" >/dev/null && note "docs refreshed from $UTILS_DIR (update-docs.sh)" ||
    note "could not refresh the docs (update-docs.sh); the copies in docs/ are used"

on_path=1
case ":$PATH:" in *":$PREFIX/bin:"*) ;; *) on_path=0 ;; esac

# ---- 3. Python environment -----------------------------------------------------
step "3/4 Making the Python environment (.venv)"
PY=$HERE/.venv/bin/python
if [ ! -x "$PY" ]; then
    python3 -m venv "$HERE/.venv" || die "could not make .venv (on Debian/Ubuntu: sudo apt install python3-venv)"
fi
pkgs=pillow
[ "$IDENTIFY" = 1 ] && pkgs="pillow anthropic"
if "$PY" -m pip install --quiet --disable-pip-version-check --upgrade $pkgs; then
    note "installed: $pkgs"
else
    note "could not install $pkgs (offline?): the web UI works without them;"
    note "images are then kept at full size and \"What fish is this?\" is off"
fi

# ---- 4. database -----------------------------------------------------------------
step "4/4 Database"
if [ -n "$DB" ]; then
    if [ -e "$DB" ]; then
        note "$DB already exists: kept as it is"
    else
        mkdir -p "$(dirname "$DB")"
        "$LIBREFISH" -p "$DB" init >/dev/null
        note "created an empty database: $DB"
    fi
else
    note "none requested (use --db PATH, or --init when starting the server)"
fi

# ---- done ------------------------------------------------------------------------
lf=
[ "$on_path" = 0 ] && lf=" --librefish $LIBREFISH"
db=${DB:-~/fishing/librefish.db}
init=
[ -z "$DB" ] && init=" --init"
cat <<DONE

Done. Start the web UI with:

    cd $HERE
    .venv/bin/python server.py --db $db$init$lf

then open http://127.0.0.1:8000 (stop it with Ctrl+C).
DONE
if [ "$on_path" = 0 ]; then
    cat <<PATHNOTE

$PREFIX/bin is not on your PATH, so the 'librefish' command is not found by
name yet. Add this line to ~/.bashrc (or ~/.profile) and open a new terminal:

    export PATH="$PREFIX/bin:\$PATH"

(After that, the --librefish option above is no longer needed.)
PATHNOTE
fi
if [ "$IDENTIFY" = 1 ]; then
    cat <<ID

For "What fish is this?": sign in once with 'ant auth login', or set
ANTHROPIC_API_KEY before starting the server (README.md, "What fish is this?").
ID
fi
