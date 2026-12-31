#!/bin/sh
# update-docs.sh: refresh the copies in docs/ that come from other places,
# so the Docs pages (docs/*.html, built by build.py) work offline.
#
#   ./update-docs.sh [LIBREFISH-UTILS-DIR]
#
# librefish-utils is looked for in the folder given, else
# $LIBREFISH_UTILS_DIR, ../librefish-utils, then ~/.local/src/librefish-utils
# (where setup.sh puts it). setup.sh runs this script for you.
#
# What is copied is listed in copy_section calls below. Each section's
# order.txt records the copied files and where they came from; the pages
# show "this page is a copy of ...". Your own .md files in a section are
# never touched; they are listed after the copies.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
DOCS=$HERE/docs

UTILS=${1:-${LIBREFISH_UTILS_DIR:-}}
if [ -z "$UTILS" ]; then
    for d in "$HERE/../librefish-utils" "$HOME/.local/src/librefish-utils"; do
        [ -d "$d/docs" ] && { UTILS=$d; break; }
    done
fi
[ -n "$UTILS" ] && [ -d "$UTILS/docs" ] || {
    echo "update-docs.sh: librefish-utils not found (give its folder as the argument)" >&2; exit 1; }
UTILS=$(cd "$UTILS" && pwd)

# copy_section SECTION REPO-NAME REPO-DIR FILE... : copy FILEs (paths inside
# REPO-DIR) into docs/SECTION/ and write docs/SECTION/order.txt
copy_section() {
    section=$1 name=$2 dir=$3; shift 3
    dest=$DOCS/$section
    mkdir -p "$dest"
    new=$(mktemp)
    for f in "$@"; do
        if [ -f "$dir/$f" ]; then
            cp "$dir/$f" "$dest/$(basename "$f")"
            printf '%s\t%s/%s\n' "$(basename "$f")" "$name" "$f" >> "$new"
            echo "  $section/$(basename "$f")  <-  $name/$f"
        else
            echo "  (skipped: $name/$f not found)"
        fi
    done
    # copies made last time that are no longer in the list: remove them
    if [ -f "$dest/order.txt" ]; then
        cut -f1 "$dest/order.txt" | while read -r old; do
            grep -q "^$old	" "$new" || { rm -f "$dest/$old"; echo "  removed old copy: $section/$old"; }
        done
    fi
    mv "$new" "$dest/order.txt"
    chmod 644 "$dest/order.txt"                  # mktemp makes it private
}

echo "docs/ <- librefish-utils ($UTILS)"
copy_section cli librefish-utils "$UTILS" \
    docs/librefish.1.md docs/librefish-yaml.1.md docs/librefish-img.1.md README.md CONTRIBUTING.md
echo "docs/ <- this web UI"
copy_section webui librefish-webui "$HERE" README.md
echo "done: rebuild the pages (restart server.py, or python3 build.py) to see them"
