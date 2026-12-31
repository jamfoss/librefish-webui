/* LibreFish web UI: light/dark and units, image gallery, map, browse and
 * search, "What fish is this?" and the add/edit form. Plain JavaScript, no
 * libraries (Leaflet is loaded only when someone presses "Show map").
 *
 * Search follows the CLI (librefish(1)):
 *   - a pattern with * or ? is a glob: case-sensitive, whole field
 *     (like `librefish search 'Lepomis*'`);
 *   - anything else is plain text, anywhere in a field, any case
 *     (like `librefish search -G sunfish`).
 * The index is a .js file (not fetched JSON) so search works from file://.
 */
(function () {
  "use strict";
  var doc = document.documentElement;
  var ROOT = document.body.getAttribute("data-root") || "";
  var FILE = location.protocol === "file:";

  // A color from the stylesheet (style.css :root), with a fallback.
  function css(name, fallback) {
    var v = getComputedStyle(doc).getPropertyValue(name).trim();
    return v || fallback;
  }

  /* ================= settings: light/dark + units ================= */
  // Saved in localStorage. Under file:// Firefox keeps a separate storage
  // per file, so the choice also rides along in the links (?lf=dark.both).
  var UNITS = ["both", "metric", "imperial"];
  var UNIT_LABEL = { both: "Both", metric: "Metric", imperial: "Imperial" };

  function save(key, value) {
    try { localStorage.setItem(key, value); } catch (e) { /* private mode */ }
  }
  function prefString() { return doc.dataset.theme + "." + doc.dataset.units; }

  var themeBtn = document.querySelector(".theme-toggle");
  var unitsBtn = document.querySelector(".units-toggle");
  function paintButtons() {
    var dark = doc.dataset.theme === "dark";
    if (themeBtn) {
      themeBtn.textContent = dark ? "☀" : "☾";
      themeBtn.setAttribute("aria-label", dark ? "Switch to light mode" : "Switch to dark mode");
    }
    if (unitsBtn) {
      var u = doc.dataset.units;
      var next = UNITS[(UNITS.indexOf(u) + 1) % UNITS.length];
      unitsBtn.textContent = UNIT_LABEL[u];
      unitsBtn.setAttribute("aria-label", "Units: " + UNIT_LABEL[u] + ". Switch to " + UNIT_LABEL[next]);
    }
  }
  if (themeBtn) themeBtn.addEventListener("click", function () {
    doc.dataset.theme = doc.dataset.theme === "dark" ? "light" : "dark";
    save("lf-theme", doc.dataset.theme);
    paintButtons(); syncUrl();
  });
  if (unitsBtn) unitsBtn.addEventListener("click", function () {
    doc.dataset.units = UNITS[(UNITS.indexOf(doc.dataset.units) + 1) % UNITS.length];
    save("lf-units", doc.dataset.units);
    paintButtons(); syncUrl();
  });
  paintButtons();

  function syncUrl() {             // keep ?lf= in this page's URL too (file:// only)
    if (!FILE) return;
    try {
      var url = new URL(location.href);
      url.searchParams.set("lf", prefString());
      history.replaceState(null, "", url);
    } catch (e) { /* ignore */ }
  }
  function carry(a) {
    if (!FILE || !a || !a.getAttribute("href")) return;
    var raw = a.getAttribute("href");
    if (/^[a-z]+:/i.test(raw) || raw.charAt(0) === "#") return;   // external or same-page
    var url = new URL(a.href);
    url.searchParams.set("lf", prefString());
    a.href = url.href;
  }
  document.addEventListener("click", function (ev) { carry(ev.target.closest && ev.target.closest("a")); }, true);
  document.querySelectorAll("form.searchbox").forEach(function (form) {
    form.addEventListener("submit", function () {
      if (!FILE) return;
      var h = form.querySelector('input[name="lf"]');
      if (!h) { h = document.createElement("input"); h.type = "hidden"; h.name = "lf"; form.appendChild(h); }
      h.value = prefString();
    });
  });

  /* ================= helpers ================= */
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function $(id) { return document.getElementById(id); }
  var PH = '<svg class="ph" viewBox="0 0 64 32" aria-hidden="true"><path fill="currentColor" d="M2 16c8-11 22-14 36-9l14-6-4 15 4 15-14-6C24 30 10 27 2 16zm40-3a2 2 0 1 0 0 .1z"/></svg>';
  var IUCN = { LC: "Least Concern", NT: "Near Threatened", VU: "Vulnerable", EN: "Endangered",
               CR: "Critically Endangered", EW: "Extinct in the Wild", EX: "Extinct", DD: "Data Deficient", NE: "Not Evaluated" };

  // The local server's answer, or {ok:false} when there is none (file://, plain web server).
  function api(path, opts) {
    if (FILE) return Promise.resolve({ ok: false, status: 0, j: { error: "Opened from a folder: start python3 server.py." } });
    return fetch(ROOT + path, opts).then(function (r) {
      return r.json().then(function (j) { return { ok: r.ok, status: r.status, j: j }; },
                          function () { return { ok: false, status: r.status, j: { error: "The server sent no JSON." } }; });
    }, function () { return { ok: false, status: 0, j: { error: "Could not reach the server." } }; });
  }

  function card(e) {
    var thumb = e.t ? '<img loading="lazy" src="' + ROOT + esc(e.t) + '" alt="">' : PH;
    var tags = "";
    if (e.k === "fish") {
      if (e.w) tags += '<span class="chip">' + esc(e.w.charAt(0).toUpperCase() + e.w.slice(1)) + "</span>";
      if (e.iu) tags += '<span class="chip" title="' + esc(IUCN[e.iu] || "") + '">' + esc(e.iu) + "</span>";
    }
    var textOnly = e.k === "docs";                     // docs pages: no picture
    return '<a class="card' + (textOnly ? " text-card" : "") + '" href="' + ROOT + esc(e.u) + '">' +
      (textOnly ? "" : '<div class="thumb">' + thumb + "</div>") +
      '<div class="body"><div class="name">' + esc(e.n) + "</div>" +
      (e.s ? '<div class="sub sci">' + esc(e.s) + "</div>" : "") +
      (e.sub ? '<div class="sub">' + esc(e.sub) + "</div>" : "") +
      (tags ? '<div class="tags">' + tags + "</div>" : "") + "</div></a>";
  }

  /* ================= gallery (swipe + arrows) ================= */
  document.querySelectorAll(".gallery").forEach(function (g) {
    var strip = g.querySelector(".slides");
    var count = g.querySelector(".gcount");
    var n = +g.dataset.count;
    if (!strip || n < 2) return;
    function current() { return Math.round(strip.scrollLeft / strip.clientWidth); }
    function go(i) { i = (i + n) % n; strip.scrollTo({ left: i * strip.clientWidth, behavior: "smooth" }); }
    g.querySelector(".prev").addEventListener("click", function () { go(current() - 1); });
    g.querySelector(".next").addEventListener("click", function () { go(current() + 1); });
    strip.addEventListener("keydown", function (ev) {
      if (ev.key === "ArrowLeft") { ev.preventDefault(); go(current() - 1); }
      if (ev.key === "ArrowRight") { ev.preventDefault(); go(current() + 1); }
    });
    var t;
    strip.addEventListener("scroll", function () {
      clearTimeout(t);
      t = setTimeout(function () { count.textContent = (current() + 1) + " / " + n; }, 60);
    }, { passive: true });
  });

  /* ================= map (Leaflet, loaded on demand) ================= */
  function loadLeaflet(done) {
    if (window.L) return done();
    var css = document.createElement("link");
    css.rel = "stylesheet"; css.href = ROOT + "static/vendor/leaflet/leaflet.css";
    document.head.appendChild(css);
    var s = document.createElement("script");
    s.src = ROOT + "static/vendor/leaflet/leaflet.js";
    s.onload = done;
    document.head.appendChild(s);
  }
  document.querySelectorAll(".map").forEach(function (box) {
    var btn = box.querySelector(".load-map");
    if (!btn) return;
    // Opened straight from a folder (file://), the browser sends no Referer,
    // and OpenStreetMap's tile servers refuse such requests (their usage policy).
    if (FILE) {
      var hint = box.querySelector(".hint");
      btn.disabled = true;
      if (hint) hint.innerHTML = "Maps need the pages served: run <code>python3 server.py</code> and open " +
        "<code>http://127.0.0.1:8000</code>.";
      return;
    }
    btn.addEventListener("click", function () {
      btn.disabled = true; btn.textContent = "Loading map…";
      loadLeaflet(function () {
        var pts = JSON.parse(box.dataset.points);
        box.innerHTML = "";
        box.classList.add("live");
        var map = L.map(box, { scrollWheelZoom: false, tap: true });
        L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
          maxZoom: 18,
          attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        }).addTo(map);
        // Fit the view to the points first: a circle can only report its
        // bounds once the map has a view.
        var bounds = null;
        pts.forEach(function (p) {
          var b = L.latLng(p.lat, p.lon).toBounds((p.r || 5000) * 2);
          bounds = bounds ? bounds.extend(b) : b;
        });
        map.fitBounds(bounds, { padding: [24, 24], maxZoom: 9 });
        pts.forEach(function (p) {
          L.circle([p.lat, p.lon], {
            radius: p.r || 5000, color: css("--map-line", "#1d6e78"), weight: 2, fillColor: css("--map-fill", "#488990"), fillOpacity: 0.35
          }).addTo(map)
            .bindPopup("<b>" + esc(p.label || "Area") + "</b>" + (p.country ? "<br>" + esc(p.country) : ""));
        });
      });
    });
  });

  /* ================= "What fish is this?" (needs server.py) ================= */
  var fid = $("fishid-form");
  if (fid) {
    var fileIn = $("fishid-file"), go = $("fishid-go");
    var prev = $("fishid-preview"), out = $("fishid-out"), left = $("fishid-left");
    var used = false;                       // true once identification is unavailable
    var off = function (msg) { used = true; go.disabled = true; fileIn.disabled = true; left.innerHTML = esc(msg); };
    api("api/identify").then(function (x) {
      if (!x.ok) return off(x.j.error || "Identification is not available.");
      left.textContent = x.j.remaining + " of " + x.j.per_day + " identifications left today (" + x.j.provider + ").";
      if (x.j.remaining <= 0) off(left.textContent);
    });
    fileIn.addEventListener("change", function () {
      var f = fileIn.files[0];
      out.innerHTML = "";
      if (!f) { prev.hidden = true; go.disabled = true; return; }
      prev.src = URL.createObjectURL(f); prev.hidden = false; go.disabled = used;
    });
    fid.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var f = fileIn.files[0];
      if (!f) return;
      go.disabled = true; go.textContent = "Looking…";
      out.innerHTML = '<p class="muted">Identifying… this can take several seconds.</p>';
      api("api/identify", { method: "POST", headers: { "Content-Type": f.type || "image/jpeg" }, body: f })
        .then(function (x) {
          go.textContent = "Identify";
          if (!x.ok) {
            out.innerHTML = '<p class="notice">' + esc(x.j.error || "Error") + "</p>";
            if (x.status === 429) off("No identifications left today."); else go.disabled = false;
            return;
          }
          var res = x.j.result, e = x.j.entry, html;
          left.textContent = x.j.remaining + " identifications left today.";
          if (!res.is_fish) {
            html = '<div class="panel"><h2>No fish found</h2><p>' + esc(res.photo_problem || "Try another photo.") + "</p></div>";
          } else {
            html = '<div class="panel fishid-result"><p class="muted">Most likely (' + esc(res.confidence) + " confidence)</p>" +
              "<h2>" + esc(res.common_name) + ' <span class="sci">' + esc(res.scientific_name) + "</span></h2>" +
              "<p>Family <b>" + esc(res.family) + "</b> · Genus <b>" + esc(res.genus) + "</b></p>" +
              "<p>" + esc(res.identification_notes) + "</p>" +
              (res.photo_problem ? '<p class="notice">' + esc(res.photo_problem) + "</p>" : "");
            if (e) {
              html += (e.description ? '<p class="lede">' + esc(e.description) + "</p>" : "") +
                '<p><a class="btn" href="' + ROOT + esc(e.url) + '">Open the ' + esc(e.common_name) + " entry</a></p>";
            } else {
              html += '<p class="muted">This species is not in your database yet. <a href="' + ROOT +
                "edit.html?table=fish&amp;new=" + encodeURIComponent(res.scientific_name) + '">Add it</a>.</p>';
            }
            if (res.alternatives && res.alternatives.length) {
              html += "<p>Could also be: " + res.alternatives.map(function (a) {
                return esc(a.common_name) + ' <span class="sci">' + esc(a.scientific_name) + "</span>";
              }).join(", ") + "</p>";
            }
            html += '<p class="muted small">Identified by AI (' + esc(x.j.provider) + ").</p></div>";
          }
          out.innerHTML = html;
          if (x.j.remaining <= 0) off("No identifications left today."); else go.disabled = false;
        });
    });
  }

  /* ================= add / edit / delete (needs server.py) ================= */
  // The fields come from `librefish-yaml template` (fields.json, embedded by
  // build.py), so the form follows the CLI's own rules. Saving sends the
  // entry as JSON to server.py, which hands it to the librefish program.
  var edEl = $("edit-data");
  if (edEl) (function () {
    var C = JSON.parse(edEl.textContent);
    var form = $("edit-form"), outBox = $("edit-out"), status = $("edit-status"), title = $("edit-title");
    var params = new URLSearchParams(location.search);
    var table = C.spec[params.get("table")] ? params.get("table") : "fish";
    var original = params.get("name") || "";     // the entry being edited ("" = a new one)
    var loaded = null;                           // the form's values as loaded (to send only changes)
    var current = null;                          // the entry as exported
    var canEdit = false;
    var NAME = { fish: "scientific_name" };      // the field that names an entry (else "name")
    var SKIP = { photos: 1 };
    var IMAGES = { thumbnail: 1, primary_photo: 1 };
    var LISTS = { baits: "bait", lures: "lure", rods: "rod" };
    var GROUPS = { scientific_name: "Names", description: "About it", habitat: "Where it lives",
      activity: "Behavior", hunting_strategy: "Feeding", catching: "Catching",
      handling: "Safety and eating", size: "Size", conservation: "Conservation",
      sources: "Sources", family: "Family, genus and links", geo: "Map areas", thumbnail: "Images" };
    var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    var TABLE_NAME = { fish: "fish", bait: "bait", lure: "lure", rod: "rod setup", family: "family", genus: "genus" };

    function nameKey() { return NAME[table] || "name"; }
    function label(k) { return (k.charAt(0).toUpperCase() + k.slice(1)).replace(/_/g, " "); }
    function enumOf(rule) { var m = /one of: (.+)$/.exec(rule); return m ? m[1].split(", ") : null; }
    function rangeOf(rule) {   // "-5 to 50", "over 0, up to 25000", "1 to 10"
      var m = /(-?\d+(?:\.\d+)?) to (-?\d+(?:\.\d+)?)/.exec(rule);
      if (m) return [parseFloat(m[1]), parseFloat(m[2]), false];
      m = /over (-?\d+(?:\.\d+)?), up to (-?\d+(?:\.\d+)?)/.exec(rule);
      return m ? [parseFloat(m[1]), parseFloat(m[2]), true] : null;
    }
    function typeOf(f) {
      var r = f.rule;
      if (IMAGES[f.key]) return "image";
      if (LISTS[f.key]) return "picklist";
      if (f.key === "active_months") return "months";
      if (f.key === "geo") return "geo";
      if (f.key === "similar_species") return "names";
      if (f.key === "sources") return "sources";
      if (/1 = yes, 0 = no/.test(r)) return "yesno";
      if (enumOf(r)) return "enum";
      if (rangeOf(r) || /^(degrees C|meters|cm|kg|grams|km\/h|years)\b/.test(r)) return "number";
      if (f.hint || f.key === "description") return "long";
      return "text";
    }

    function field(f) {
      var t = typeOf(f), id = "ef-" + f.key, req = /required/.test(f.rule);
      var help = f.hint || f.rule.replace(/required;?\s*/, "");
      var h = "";
      if (t === "enum" || t === "yesno") {
        var opts = t === "yesno" ? [["1", "yes"], ["0", "no"]] :
          enumOf(f.rule).map(function (v) { return [v, v.replace(/_/g, " ")]; });
        h = '<select id="' + id + '" name="' + f.key + '"><option value=""></option>' +
          opts.map(function (o) { return '<option value="' + esc(o[0]) + '">' + esc(o[1]) + "</option>"; }).join("") + "</select>";
        help = "";
      } else if (t === "number") {
        var rg = rangeOf(f.rule);
        h = '<input type="number" step="any" inputmode="decimal" id="' + id + '" name="' + f.key + '"' +
          (rg ? ' min="' + rg[0] + '" max="' + rg[1] + '"' : "") + ">";
      } else if (t === "months") {
        h = '<div class="ef-months" id="' + id + '">' + MONTHS.map(function (m, i) {
          return '<label><input type="checkbox" name="active_months" value="' + (i + 1) + '">' + m + "</label>"; }).join("") + "</div>";
        help = "months when it is most active or best to catch";
      } else if (t === "picklist") {
        var names = C.names[LISTS[f.key]] || [];
        h = names.length ? '<details class="ef-pick"><summary>Choose ' + f.key + ' <span class="muted" data-count="' + f.key + '"></span></summary><div>' +
          names.map(function (n) { return '<label><input type="checkbox" name="' + f.key + '" value="' + esc(n) + '">' + esc(n) + "</label>"; }).join("") +
          "</div></details>" : '<p class="muted small">No ' + f.key + " in the database yet: add them first.</p>";
        help = "";
      } else if (t === "image") {
        h = '<input type="file" id="' + id + '" name="' + f.key + '" accept="image/png,image/jpeg,image/webp">' +
          '<label class="ef-remove" hidden><input type="checkbox" name="_remove_' + f.key + '"> remove the current image</label>';
        help = f.key === "thumbnail" ? "a picture for lists and cards (PNG, JPEG or WebP)" : "the main photo on the entry page";
      } else if (t === "long" || t === "sources" || t === "geo") {
        h = '<textarea id="' + id + '" name="' + f.key + '" rows="' + (t === "long" ? 4 : 3) + '"></textarea>';
        if (t === "sources") help = "one source per line: Publisher, title: link";
        if (t === "geo") help = "one area per line: latitude, longitude, radius in meters, country, label — e.g. 40.29, -76.67, 3000, US, Swatara Creek (PA)";
      } else {
        var dl = { family: "family", genus: "genus", similar_species: "fish" }[f.key];
        h = '<input type="text" id="' + id + '" name="' + f.key + '"' + (dl ? ' list="dl-' + dl + '"' : "") + ' autocomplete="off">';
        if (t === "names") help = "scientific names of other fish in this database, comma-separated";
        if (f.key === "family" || f.key === "genus") help = "a name; created if new";
      }
      return '<div class="ef ef-' + t + '"><label for="' + id + '">' + label(f.key) +
        (req ? ' <span class="req">*</span>' : "") + "</label>" + h +
        (help ? '<small class="muted">' + esc(help) + "</small>" : "") + "</div>";
    }

    function render() {
      var h = ["family", "genus", "fish"].map(function (k) {
        return '<datalist id="dl-' + k + '">' + C.names[k].map(function (n) { return '<option value="' + esc(n) + '">'; }).join("") + "</datalist>";
      }).join("");
      C.spec[table].forEach(function (f) {
        if (SKIP[f.key]) return;
        if (table === "fish" && GROUPS[f.key]) h += "<h3>" + GROUPS[f.key] + "</h3>";
        else if (table !== "fish" && f.key === "thumbnail") h += "<h3>Images</h3>";
        h += field(f);
      });
      h += '<div class="ef-actions"><button class="btn" type="submit" id="ef-save">Save</button>' +
        (original ? '<button class="btn ghost" type="button" id="ef-delete">Delete this ' + TABLE_NAME[table] + "</button>" : "") +
        "</div>";
      form.innerHTML = h;
      outBox.hidden = true;
      title.textContent = original ? "Edit " + original : "Add a " + TABLE_NAME[table];
      document.title = title.textContent + " · LibreFish";
      document.querySelectorAll(".edit-tables .chip").forEach(function (b) {
        b.setAttribute("aria-selected", b.getAttribute("data-table") === table ? "true" : "false");
        b.hidden = !!original && b.getAttribute("data-table") !== table;   // editing: one table only
      });
      if (original) $("ef-delete").addEventListener("click", remove);
      if (params.get("new") && !original && table === "fish") form.elements.scientific_name.value = params.get("new");
      counts();
      lock();
    }
    function lock() { var b = $("ef-save"); if (b) b.disabled = !canEdit; var d = $("ef-delete"); if (d) d.disabled = !canEdit; }
    function counts() {
      form.querySelectorAll("[data-count]").forEach(function (s) {
        var n = form.querySelectorAll('input[name="' + s.getAttribute("data-count") + '"]:checked').length;
        s.textContent = n ? "(" + n + " chosen)" : "";
      });
    }

    // ---- form <-> entry JSON ----
    function geoText(list) {
      return (list || []).map(function (g) {
        return [g.latitude, g.longitude, g.radius_meters == null ? "" : g.radius_meters, g.country || "", g.label || ""].join(", ");
      }).join("\n");
    }
    function fill(entry) {
      C.spec[table].forEach(function (f) {
        var t = typeOf(f), v = entry[f.key], el = form.elements[f.key];
        if (SKIP[f.key] || v === undefined) return;
        if (t === "image") {
          var rm = form.querySelector('input[name="_remove_' + f.key + '"]');
          if (rm && v) { rm.parentNode.hidden = false; }
        } else if (t === "months" || t === "picklist") {
          form.querySelectorAll('input[name="' + f.key + '"]').forEach(function (c) {
            c.checked = (v || []).map(String).indexOf(c.value) >= 0;
          });
        } else if (t === "names") el.value = (v || []).join(", ");
        else if (t === "geo") el.value = geoText(v);
        else if (el) el.value = v == null ? "" : String(v);
      });
      counts();
    }
    // The form as entry JSON: every field, null when empty; and the problems found.
    function collect() {
      var d = {}, p = [];
      C.spec[table].forEach(function (f) {
        var t = typeOf(f), k = f.key, el = form.elements[k];
        if (SKIP[k] || t === "image") return;
        var val = null;
        if (t === "months" || t === "picklist") {
          var picked = [];
          form.querySelectorAll('input[name="' + k + '"]:checked').forEach(function (c) { picked.push(t === "months" ? +c.value : c.value); });
          val = picked.length ? picked : null;
        } else if (!el) {
          return;
        } else if (t === "number" || t === "yesno") {
          var s = el.value.trim();
          if (s !== "") {
            val = Number(s);
            var rg = rangeOf(f.rule);
            if (!isFinite(val)) p.push(label(k) + " must be a number.");
            else if (rg && (rg[2] ? (val <= rg[0] || val > rg[1]) : (val < rg[0] || val > rg[1])))
              p.push(label(k) + " must be " + (rg[2] ? "over " + rg[0] + ", up to " : "from " + rg[0] + " to ") + rg[1] + ".");
          }
        } else if (t === "names") {
          var list = el.value.split(",").map(function (x) { return x.trim(); }).filter(Boolean);
          val = list.length ? list : null;
        } else if (t === "geo") {
          var areas = [];
          el.value.split(/\r?\n/).forEach(function (line, i) {
            if (!line.trim()) return;
            var parts = line.split(",");
            if (parts.length < 5) { p.push("Map area line " + (i + 1) + ": needs latitude, longitude, radius, country, label."); return; }
            var lat = Number(parts[0]), lon = Number(parts[1]), r = parts[2].trim() === "" ? null : Number(parts[2]);
            if (!isFinite(lat) || !isFinite(lon) || (r !== null && !isFinite(r))) { p.push("Map area line " + (i + 1) + ": latitude, longitude and radius must be numbers."); return; }
            areas.push({ latitude: lat, longitude: lon, radius_meters: r, country: parts[3].trim() || null,
                         label: parts.slice(4).join(",").trim() || null });
          });
          val = areas.length ? areas : null;
        } else {
          val = el.value.replace(/\r\n/g, "\n").trim() || null;
        }
        d[k] = val;
        if (/required/.test(f.rule) && val === null) p.push(label(k) + " is required.");
      });
      Object.keys(d).forEach(function (k) {                 // a _min above its _max
        var m = /^(.*)_max$/.exec(k);
        if (m && typeof d[k] === "number" && typeof d[m[1] + "_min"] === "number" && d[m[1] + "_min"] > d[k])
          p.push(label(m[1] + "_min") + " is bigger than " + label(k) + ".");
      });
      return { data: d, problems: p };
    }
    function readImages() {          // chosen files -> {field: {name, data (base64)} or null}
      var jobs = [], images = {};
      Object.keys(IMAGES).forEach(function (k) {
        var el = form.elements[k];
        if (!el) return;
        var rm = form.querySelector('input[name="_remove_' + k + '"]');
        if (el.files && el.files[0]) {
          var f = el.files[0];
          jobs.push(new Promise(function (ok, fail) {
            var r = new FileReader();
            r.onload = function () { images[k] = { name: f.name, data: String(r.result).split(",")[1] || "" }; ok(); };
            r.onerror = fail;
            r.readAsDataURL(f);
          }));
        } else if (rm && rm.checked) images[k] = null;
      });
      return Promise.all(jobs).then(function () { return images; });
    }

    function show(ok, html) {
      outBox.hidden = false;
      outBox.className = "panel " + (ok ? "ok" : "bad");
      outBox.innerHTML = html;
      outBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    form.addEventListener("change", counts);
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      if (!canEdit) return;
      var c = collect();
      if (c.problems.length) {
        return show(false, "<b>Please fix these first:</b><ul>" + c.problems.map(function (x) { return "<li>" + esc(x) + "</li>"; }).join("") + "</ul>");
      }
      var data = {};
      Object.keys(c.data).forEach(function (k) {
        if (original) {                     // editing: only what changed (null clears a field)
          if (JSON.stringify(c.data[k]) !== JSON.stringify(loaded[k])) data[k] = c.data[k];
        } else if (c.data[k] !== null) data[k] = c.data[k];
      });
      readImages().then(function (images) {
        if (!Object.keys(data).length && !Object.keys(images).length) return show(true, "Nothing was changed.");
        $("ef-save").disabled = true; $("ef-save").textContent = "Saving…";
        api("api/entry", { method: "POST", headers: { "Content-Type": "application/json" },
                           body: JSON.stringify({ table: table, original: original, data: data, images: images }) })
          .then(function (x) {
            $("ef-save").textContent = "Save"; lock();
            if (!x.ok) return show(false, "<b>Not saved:</b> " + esc(x.j.error || "error"));
            var name = x.j.name;
            show(true, "<b>Saved</b> (" + esc(x.j.result) + "). " +
              '<a href="' + ROOT + esc(x.j.url) + '">Open ' + esc(name) + "</a> · " +
              '<a href="' + ROOT + "edit.html?table=" + table + '">Add another ' + esc(TABLE_NAME[table]) + "</a>");
            if (!original) form.reset();
            else if (name !== original) {      // renamed: keep editing it under its new name
              history.replaceState(null, "", "edit.html?table=" + table + "&name=" + encodeURIComponent(name));
              original = name; title.textContent = "Edit " + name;
            }
            if (original) loaded = collect().data;
          });
      }, function () { show(false, "Could not read the image file."); });
    });

    function remove() {
      if (!canEdit || !confirm("Delete " + original + " from the database? This cannot be undone.")) return;
      api("api/delete", { method: "POST", headers: { "Content-Type": "application/json" },
                          body: JSON.stringify({ table: table, name: original }) })
        .then(function (x) {
          if (!x.ok) return show(false, "<b>Not deleted:</b> " + esc(x.j.error || "error"));
          form.innerHTML = "";
          show(true, "<b>Deleted</b> " + esc(original) + '. <a href="' + ROOT + 'index.html">Home</a> · ' +
            '<a href="' + ROOT + "edit.html?table=" + table + '">Add a ' + esc(TABLE_NAME[table]) + "</a>");
        });
    }

    document.querySelectorAll(".edit-tables .chip").forEach(function (b) {
      b.addEventListener("click", function () {
        if (original) return;
        table = b.getAttribute("data-table");
        history.replaceState(null, "", "edit.html?table=" + table);
        render();
      });
    });

    render();
    api("api/status").then(function (x) {
      canEdit = x.ok && x.j.edit;
      if (!canEdit) {
        status.hidden = false;
        status.textContent = x.ok ? (x.j.edit === false ? "Editing is switched off on this server." : "") :
          "Saving needs the local server: start the web UI with python3 server.py --db YOUR.db, then open http://127.0.0.1:8000.";
      }
      lock();
      if (!original) return;
      if (!x.ok) { form.innerHTML = ""; return; }
      api("api/entry?table=" + table + "&name=" + encodeURIComponent(original)).then(function (y) {
        if (!y.ok) { form.innerHTML = ""; return show(false, esc(y.j.error || "Could not load the entry.")); }
        current = y.j; fill(current); loaded = collect().data;
      });
    });
  })();

  /* ================= browse page ================= */
  var results = $("results");
  if (!results || !window.LF_INDEX) return;
  var input = $("q");
  var countEl = $("count");
  var state = { type: "fish", water: "" };

  function globToRegExp(glob) {
    var re = "";
    for (var i = 0; i < glob.length; i++) {
      var c = glob[i];
      if (c === "*") re += ".*";
      else if (c === "?") re += ".";
      else re += c.replace(/[.+^${}()|[\]\\]/g, "\\$&");
    }
    return new RegExp("^" + re + "$");
  }
  function matcher(q) {
    if (!q) return function () { return true; };
    if (/[*?]/.test(q)) {
      var re = globToRegExp(q);
      return function (fields) { return fields.some(function (f) { return re.test(f); }); };
    }
    var low = q.toLowerCase();
    return function (fields) { return fields.some(function (f) { return f.toLowerCase().indexOf(low) !== -1; }); };
  }

  function render() {
    var q = input.value.trim();
    var m = matcher(q);
    var list = window.LF_INDEX.filter(function (e) {
      if (state.type !== "all" && e.k !== state.type) return false;
      if (state.water && e.w !== state.water) return false;
      return m(e.f);
    });
    results.innerHTML = list.map(card).join("") ||
      '<p class="empty">No matches. Plain words match anywhere in a name; patterns with <code>*</code> or <code>?</code> match the whole name, case-sensitive.</p>';
    countEl.textContent = list.length + (list.length === 1 ? " entry" : " entries") +
      (q ? (/[*?]/.test(q) ? " (glob match)" : " (text match)") : "");
    try {
      var url = new URL(location.href);
      if (q) url.searchParams.set("q", q); else url.searchParams.delete("q");
      url.searchParams.set("type", state.type);
      history.replaceState(null, "", url);
    } catch (e) { /* ignore */ }
  }
  function group(name, key) {
    document.querySelectorAll('[data-group="' + name + '"] button').forEach(function (b) {
      b.addEventListener("click", function () {
        state[key] = b.dataset.value;
        document.querySelectorAll('[data-group="' + name + '"] button').forEach(function (o) {
          o.setAttribute("aria-pressed", String(o === b));
        });
        document.querySelector('[data-group="water"]').hidden = state.type !== "fish" && state.type !== "all";
        render();
      });
    });
  }
  group("type", "type");
  group("water", "water");
  var params = new URLSearchParams(location.search);
  if (params.get("q")) input.value = params.get("q");
  var t0 = params.get("type") || (params.get("q") ? "all" : "fish");
  var tb = document.querySelector('[data-group="type"] button[data-value="' + t0 + '"]');
  if (tb) tb.click(); else render();
  input.addEventListener("input", render);
})();
