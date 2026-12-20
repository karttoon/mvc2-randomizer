#!/usr/bin/env python3
"""stagegal.py - stage-gallery data for the Stage Gallery tab.

Reads the downloaded stage manifest (stages/stages.json), preview JPGs
(stages/previews/) and payloads (stages/bins/). Verdicts live in
stage_verdicts.json: {variant_key: "delete"} excludes a variant from the
randomizer pool - everything is IN the pool by default. Keys match the
engine's pool keys: d_00 (default), m_00 (author edit), m_CV (custom),
c_04_68776038 / c_XX_a6920569 (community).
"""
import os, json, re

from PIL import Image

import config

# Slot ids in game order (mirrors mvc2_data.stages.STAGE_SLOTS)
SLOTS = ["00", "01", "02", "03", "04", "05", "06", "07", "08",
         "09", "0A", "0B", "0C", "0D", "0E", "0F", "10"]
TRAINING = "0B"

KIND_LABEL = {"default": "Default", "edit": "Edit", "retexture": "Retexture",
              "port": "Port", "original": "Custom",
              "custom": "Your own", "imported": "Imported"}

# Mesh marker present only in cross-slot "pipeline" ports (repacked to merge into
# any animated slot). Slim training-only customs lack it.
PORT_MESH_MARK = bytes.fromhex("fec0a148")

# Short tags for the games ports came from. Stage names repeat across games
# (e.g. "Code Red"), so the gallery and lock dropdowns prefix a port's name
# with its game tag (note 3).
GAME_ABBR = {
    "Marvel Super Heroes vs. Street Fighter": "MSHvSF",
    "Marvel vs. Capcom": "MvC1",
    "X-Men vs. Street Fighter": "XvSF",
    "Capcom vs. SNK 2": "CvS2",
    "Street Fighter Alpha 2": "SFA2",
    "Street Fighter Alpha 3": "SFA3",
    "Darkstalkers": "DS",
    "Mega Man": "MM",
    "Red Earth": "RedE",
    "Dragon Ball Z": "DBZ",
    "Dragon Ball FighterZ": "DBFZ",
    "Guilty Gear X": "GGX",
    "Kabuki Klash": "KK",
    "Marvel Super Heroes": "MSH",
    "Mortal Kombat II": "MKII",
    "Resident Evil": "RE",
    "Street Fighter II": "SFII",
    "Street Fighter III: 3rd Strike": "SF3S",
    "Street Fighter III: New Generation": "SF3NG",
    "X-Men: Children of the Atom": "CotA",
    "Ultimate Marvel vs. Capcom 3": "UMvC3",
    "Tatsunoko vs. Capcom: Ultimate All-Stars": "TvCUAS",
}
_TAGS = {"mtime": None, "tags": {}}      # stages.json "gameTags", re-read when it changes


def _gallery_tags():
    """{game: tag} the gallery itself ships (optional "gameTags" in stages.json),
    so a new game can get its tag without an app release."""
    path = os.path.join(config.STAGES, "stages.json")
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return {}
    if mt != _TAGS["mtime"]:
        tags = (manifest() or {}).get("gameTags")
        _TAGS.update(mtime=mt, tags={k: v for k, v in tags.items()
                                     if isinstance(v, str) and v.strip()}
                     if isinstance(tags, dict) else {})
    return _TAGS["tags"]


def derive_abbr(game):
    """Tag for a game nobody listed: "vs" -> v, numbers and roman numerals kept
    whole, capitals inside a word counted (FighterZ -> FZ)."""
    out = ""
    for w in re.findall(r"[A-Za-z0-9]+", game):
        if w.lower() in ("vs", "versus"):
            out += "v"
        elif w.isdigit() or re.fullmatch(r"[IVX]{2,}", w):
            out += w
        elif w.isupper():
            out += w[0]
        else:
            out += "".join(c for c in w if c.isupper())
    return out if len(out) > 1 else game


def game_abbr(game):
    """Short tag for a game name: the gallery's own, else our list, else derived."""
    if not game:
        return ""
    return _gallery_tags().get(game) or GAME_ABBR.get(game) or derive_abbr(game)


def display_name(v):
    """Variant name for the UI, prefixed with the game tag when it's a port
    from a specific game (names repeat across games)."""
    ab = game_abbr(v.get("game"))
    return f"{ab} - {v['name']}" if ab else v["name"]


def manifest():
    try:
        with open(os.path.join(config.STAGES, "stages.json"),
                  encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def load_verdicts():
    try:
        with open(config.STAGE_VERDICTS_JSON, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_verdicts(v):
    with open(config.STAGE_VERDICTS_JSON, "w", encoding="utf-8") as f:
        json.dump(v, f, indent=1, sort_keys=True)


# Three states, mirroring palettes: verdict absent = new/unreviewed,
# "keep" = kept, "delete" = rejected.
KEEP = "keep"
REJECT = "delete"


def set_verdict(key, verdict):
    """Set a variant's verdict to KEEP/REJECT, or clear it (verdict=None)."""
    v = load_verdicts()
    if verdict is None:
        v.pop(key, None)
    else:
        v[key] = verdict
    save_verdicts(v)


def _preview(name):
    if not name:
        return None
    p = os.path.join(config.STAGES, "previews", name)
    return p if os.path.isfile(p) else None


def _bin_path(name):
    if not name:
        return None
    p = os.path.join(config.STAGES, "bins", name)
    return p if os.path.isfile(p) else None


def _bin_exists(name):
    return bool(_bin_path(name))


def _variant(key, name, author, kind, media, tex, pol=None, game=None):
    media = media or {}
    return {
        "key": key, "name": name, "author": author, "kind": kind,
        "game": game,
        "tex_path": _bin_path(tex), "pol_path": _bin_path(pol),
        "thumb": _preview(media.get("thumb")),
        "views": {k: _preview(media.get(mk))
                  for k, mk in (("C", "c"), ("L", "l"), ("R", "r"))
                  if _preview(media.get(mk))},
        "has_bin": _bin_exists(tex) and (pol is None or _bin_exists(pol)),
    }


def sections():
    """[(title, [variant, ...]), ...] - one section per stage slot in game
    order, plus a final section with the slot-agnostic training-pool stages
    (ports / customs). Empty list when no stage data is downloaded."""
    m = manifest()
    if not m:
        return []
    by_slot = {s: [] for s in SLOTS}
    training_extra = []
    slot_titles = {}

    for e in m.get("stages", []):
        sid = e.get("id", "")
        name = e.get("n", sid)
        if sid in by_slot:
            slot_titles[sid] = name
            by_slot[sid].append(_variant(
                f"d_{sid}", "Default", "Capcom", "default",
                e.get("def"), f"d_{sid}_tex.BIN"))
            if e.get("tex"):
                by_slot[sid].append(_variant(
                    f"m_{sid}", name, e.get("author", "?"), "edit",
                    e.get("mod"), e.get("tex")))
        elif e.get("tex"):
            training_extra.append(_variant(
                f"m_{sid}", name, e.get("author", "?"), "original",
                e.get("mod"), e.get("tex"), pol=f"m_{sid}_pol.BIN"))

    for c in m.get("community", []):
        sid = c.get("stageId", "")
        v = _variant(f"c_{sid}_{c.get('sub', '')}",
                     c.get("name") or c.get("title") or c.get("sub", "?"),
                     c.get("author", "?"), c.get("kind", "retexture"),
                     c, c.get("tex"), pol=c.get("pol"), game=c.get("game"))
        if sid in by_slot:
            by_slot[sid].append(v)
        else:
            training_extra.append(v)

    # Drop-in custom stages. Recognized names join their pool (marked with a
    # reason and never rolled when invalid); unrecognized names show up via
    # pending_customs() so the user can assign them to a stage in the app.
    recognized, _pending = custom_stage_scan()
    imported = imported_stages()
    for (slot, name), files in sorted(recognized.items()):
        invalid = None
        if "tex" not in files:
            invalid = "missing the tex file"
        elif slot == "XX" and not files.get("pol"):
            invalid = "a full custom stage needs both pol and tex"
        elif (slot != "XX" and files.get("pol") and _pol_models(files["pol"]) == 1
              and not _has_mesh_marker(files["pol"])):
            invalid = ("a slim single-model POL only works in Training - "
                       "assign it there as a full custom stage")
        elif slot != "XX" and not files.get("pol"):
            # a pipeline port pinned to this slot is repacked+merged into it, so
            # it needn't match the slot's stock TEX size; anything else must.
            d_tex = os.path.join(config.STAGES, "bins", f"d_{slot}_tex.BIN")
            if (os.path.isfile(d_tex) and os.path.isfile(files["tex"])
                    and os.path.getsize(files["tex"]) != os.path.getsize(d_tex)):
                invalid = (f"TEX size doesn't fit slot {slot} - if it's a "
                           f"full custom stage it belongs to Training")
        thumb = files.get("thumb")
        v = {"key": f"u_{slot}_{name}", "name": name, "author": "you",
             "kind": "custom", "game": None, "thumb": thumb,
             "tex_path": files.get("tex"), "pol_path": files.get("pol"),
             "views": ({"C": thumb} if thumb else {}),
             "has_bin": invalid is None, "invalid": invalid}
        imp = imported.get(f"{slot}_{name}")
        if imp is not None:
            # Taken from a game file: may be a merge made for that one slot,
            # so it stays in the slot it came from (never cross-slot).
            v["kind"] = "imported"
            v["imported"] = True
            v["from_slot"] = imp.get("slot") or (TRAINING if slot == "XX" else slot)
        if slot == "XX":
            training_extra.append(v)
        elif slot in by_slot:
            by_slot[slot].append(v)

    # One section per slot in game order (defaults, edits, slot-specific
    # retextures). Ports/customs get their own game-grouped sections below - a
    # port's verdict is shared across every slot it can roll into, so it appears
    # once here, not once per slot.
    slot_secs = []
    for sid in SLOTS:
        title = f"STG {sid}  -  {slot_titles.get(sid, sid)}"
        slot_secs.append((title, by_slot[sid]))

    # Port sections: custom & ported stages grouped by source game (note 2).
    # These roll into any slot they fit - Training always, animated slots when
    # cross-slot merge is enabled. Ungrouped / user drop-ins come last.
    for v in training_extra:
        v["xx"] = True
    groups = {}
    for v in training_extra:
        groups.setdefault(v.get("game"), []).append(v)
    port_secs = []
    for game in sorted(groups, key=lambda g: (g is None, game_abbr(g), g or "")):
        vs = sorted(groups[game], key=lambda v: v["name"].lower())
        # "Ports:" (no "  -  ") so the tree keeps the whole tag; abbrev stays
        # short in the narrow slot list, full game name shows on the card.
        label = game_abbr(game) or (game if game else "Custom")
        port_secs.append((f"Ports: {label}", vs))
    return slot_secs + port_secs


def imported_stages():
    """{base: {"slot", "pol", "tex", "source"}} from custom/stages/imported.json."""
    try:
        with open(os.path.join(config.CUSTOM, "stages", "imported.json"),
                  encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _pol_models(pol_path):
    """Model count from a POL header (u32 at offset 4), or None."""
    try:
        with open(pol_path, "rb") as f:
            head = f.read(8)
        return int.from_bytes(head[4:8], "little")
    except OSError:
        return None


def _has_mesh_marker(pol_path):
    """True if a POL is a cross-slot pipeline port (mergeable into any slot)."""
    try:
        with open(pol_path, "rb") as f:
            return PORT_MESH_MARK in f.read()
    except OSError:
        return False


def slot_lock_options(distribute_ports=False, slot_fits=None):
    """[(slot_id, short_title, [variant, ...]), ...] for the 17 slots - what each
    Lock Selections dropdown offers. Training always offers every port (raw);
    when cross-slot merge is on, each animated slot offers only the pipeline
    ports that actually FIT it. Fit is the engine's two-axis rule, passed in as
    slot_fits {slot_id: {port_key, ...}}; without it (not yet computed) every
    pipeline port is offered as a fallback."""
    secs = sections()
    slot_secs, port_secs = secs[:len(SLOTS)], secs[len(SLOTS):]
    ports = [v for _t, vs in port_secs for v in vs]
    pipeline = [p for p in ports
                if p.get("pol_path") and _has_mesh_marker(p["pol_path"])
                and not p.get("imported")]
    out = []
    for sid, (title, vs) in zip(SLOTS, slot_secs):
        short = title.split("  -  ", 1)[-1]
        opts = list(vs)
        if sid == TRAINING:
            opts += ports
        elif distribute_ports:
            if slot_fits is not None:
                keys = slot_fits.get(sid, set())
                opts += [p for p in pipeline if p["key"] in keys]
            else:
                opts += pipeline                 # fit map unknown: offer all
        out.append((sid, short, opts))
    return out


# ---- custom stage drop-ins -------------------------------------------------

def custom_stage_scan():
    """(recognized, pending) from custom/stages/.

    recognized: {(slot_or_XX, name): {'tex': path, 'pol': path, 'thumb': path}}
      - our convention  <slot|XX>_<Name>_<tex|pol>.BIN
      - game-native     STG<slot|XX><POL|TEX>.BIN
    pending: [{'stem', 'tex', 'pol', 'other': [paths]}] - files whose names
      don't say which stage they belong to; the app asks the user.
    """
    cdir = os.path.join(config.CUSTOM, "stages")
    recognized, pending = {}, {}
    if not os.path.isdir(cdir):
        return recognized, []
    for f in sorted(os.listdir(cdir)):
        low = f.lower()
        path = os.path.join(cdir, f)
        if low.endswith(".jpg"):
            m = re.match(r"^(XX|[0-9A-F]{2})_(.+)_thumb\.jpg$", f, re.I)
            if m:
                recognized.setdefault((m.group(1).upper(), m.group(2)),
                                      {})["thumb"] = path
            continue
        if not low.endswith(".bin"):
            continue
        m = re.match(r"^(XX|[0-9A-F]{2})_(.+)_(tex|pol)\.BIN$", f, re.I)
        if m:
            recognized.setdefault((m.group(1).upper(), m.group(2)),
                                  {})[m.group(3).lower()] = path
            continue
        m = re.match(r"^STG(XX|[0-9A-F]{2})(POL|TEX)\.BIN$", f, re.I)
        if m:                            # STGXX = full custom stage for Training
            slot = m.group(1).upper()
            recognized.setdefault((slot, f"stg{slot.lower()}"),
                                  {})[m.group(2).lower()] = path
            continue
        stem, part = _split_poltex(f)
        key = stem.lower() or "stage"
        item = pending.setdefault(key, {"stem": stem or "stage", "tex": None,
                                        "pol": None, "other": []})
        if part:
            item[part] = path            # pol/tex file -> pairs by shared stem
        else:
            item["other"].append(path)   # no recognizable pol/tex token
    return recognized, list(pending.values())


def _split_poltex(name):
    """(stem, 'pol'|'tex'|None) for a .BIN drop-in whose name isn't in our
    convention. A pol/tex token counts wherever it sits as long as it's at the
    end or followed by a separator (so STGXXPOL, my_pol_v2, name-tex all pair,
    while a stray 'pol' inside a word like 'metropolis' is ignored). The stem
    is the rest of the name, so a stage's pol and tex share one stem."""
    base = name[:-4] if name[-4:].lower() == ".bin" else name
    best = None
    for m in re.finditer(r"(?i)pol|tex", base):
        after = base[m.end()] if m.end() < len(base) else ""
        if after == "" or after in " ._-":
            best = m                     # keep the last qualifying token
    if not best:
        return base, None
    stem = base[:best.start()] + base[best.end():]
    stem = re.sub(r"[ ._-]+", "_", stem).strip("_")
    return stem, base[best.start():best.end()].lower()


def pending_customs():
    return custom_stage_scan()[1]


def candidate_slots(item):
    """Slots whose default TEX size matches this drop-in; pairs may also be a
    full custom stage for the training pool ('XX' candidate, listed first)."""
    out = []
    if item.get("tex") and item.get("pol"):
        out.append("XX")
    if item.get("tex"):
        try:
            size = os.path.getsize(item["tex"])
        except OSError:
            return out
        for slot in SLOTS:
            d = os.path.join(config.STAGES, "bins", f"d_{slot}_tex.BIN")
            if os.path.isfile(d) and os.path.getsize(d) == size:
                out.append(slot)
    return out


def assign_custom(item, target):
    """Rename a pending drop-in into the convention for `target` ('XX' or a
    slot id). Returns the new base name, or raises on trouble."""
    stem = re.sub(r"[^A-Za-z0-9\-]+", "-", item["stem"]).strip("-") or "stage"
    cdir = os.path.join(config.CUSTOM, "stages")
    base = f"{target}_{stem}"
    n = 2
    while any(os.path.exists(os.path.join(cdir, f"{base}_{p}.BIN"))
              for p in ("tex", "pol")):
        base = f"{target}_{stem}-{n}"
        n += 1
    for part in ("tex", "pol"):
        if item.get(part):
            os.rename(item[part], os.path.join(cdir, f"{base}_{part}.BIN"))
    return base


# ---- playlists ------------------------------------------------------------
# Named sets of stages that randomize together ("Retextures", "2D stages", one
# ported game...). Stored as {"playlists": {name: [variant_key, ...]},
# "editing": name}. Which playlist Randomize uses is the config key
# "stage_playlist" (null = all kept stages).

def load_playlists():
    try:
        with open(config.STAGE_PLAYLISTS_JSON, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        d = {}
    pl = d.get("playlists") if isinstance(d, dict) else None
    d = {"playlists": pl if isinstance(pl, dict) else {},
         "editing": d.get("editing") if isinstance(d, dict) else None}
    if d["editing"] not in d["playlists"]:
        d["editing"] = next(iter(d["playlists"]), None)
    return d


def save_playlists(d):
    with open(config.STAGE_PLAYLISTS_JSON, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, sort_keys=True)


def playlist_keys(name):
    """The stage keys in a playlist (empty list if it doesn't exist)."""
    return list(load_playlists()["playlists"].get(name) or [])


def playlist_create(name):
    d = load_playlists()
    d["playlists"].setdefault(name, [])
    d["editing"] = name
    save_playlists(d)


def playlist_rename(old, new):
    d = load_playlists()
    if old in d["playlists"] and new and new not in d["playlists"]:
        d["playlists"][new] = d["playlists"].pop(old)
        if d["editing"] == old:
            d["editing"] = new
        save_playlists(d)
        return True
    return False


def playlist_delete(name):
    d = load_playlists()
    d["playlists"].pop(name, None)
    if d["editing"] == name:
        d["editing"] = next(iter(d["playlists"]), None)
    save_playlists(d)


def playlist_set_editing(name):
    d = load_playlists()
    if name in d["playlists"]:
        d["editing"] = name
        save_playlists(d)


def playlist_toggle(name, key):
    """Add/remove one stage. Returns True if it's now in the playlist."""
    d = load_playlists()
    keys = d["playlists"].setdefault(name, [])
    if key in keys:
        keys.remove(key)
        now = False
    else:
        keys.append(key)
        now = True
    save_playlists(d)
    return now


def load_locks():
    """{slot_id: variant_key} for slots pinned to one stage."""
    try:
        with open(config.STAGE_LOCKS_JSON, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def set_lock(slot, key):
    """Pin a slot to a variant key, or clear the pin with key=None."""
    locks = load_locks()
    if key:
        locks[slot] = key
    else:
        locks.pop(slot, None)
    with open(config.STAGE_LOCKS_JSON, "w", encoding="utf-8") as f:
        json.dump(locks, f, indent=1, sort_keys=True)


# ---- "new" = no verdict yet (mirrors palettes) -----------------------------

def all_keys(secs=None):
    secs = secs if secs is not None else sections()
    return {v["key"] for _t, vs in secs for v in vs}


def new_keys(secs=None):
    """Variant keys with no verdict yet (never kept or rejected)."""
    secs = secs if secs is not None else sections()
    v = load_verdicts()
    return {x["key"] for _t, vs in secs for x in vs if x["key"] not in v}


def counts():
    """(total, rejected, new) across all variants, for the status line."""
    secs = sections()
    v = load_verdicts()
    total = new = rejected = 0
    for _t, vs in secs:
        for x in vs:
            total += 1
            verdict = v.get(x["key"])
            if verdict == REJECT:
                rejected += 1
            elif verdict is None:
                new += 1
    return total, rejected, new


def thumb_image(variant, width=200):
    """PIL image for a variant's thumbnail (gray placeholder if missing)."""
    path = variant.get("thumb")
    if path:
        try:
            im = Image.open(path).convert("RGB")
            h = max(1, int(im.height * width / im.width))
            return im.resize((width, h), Image.LANCZOS)
        except Exception:
            pass
    if variant.get("author") == "you":
        return custom_tile(variant, width)
    return Image.new("RGB", (width, int(width * 3 / 4)), (60, 60, 66))


def _font(size, bold=False):
    from PIL import ImageFont
    for name in (("segoeuib.ttf", "arialbd.ttf") if bold else ("segoeui.ttf", "arial.ttf")):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def custom_tile(variant, width=200, height=None):
    """A drawn card for a stage with no preview (your own / imported files):
    same 4:3 shape as the gallery thumbnails, a stage icon, what it is, its
    name and the slot it belongs to."""
    from PIL import ImageDraw
    height = height or int(width * 3 / 4)
    imported = variant.get("imported") or variant.get("kind") == "imported"
    bg, accent = ((44, 52, 74), (120, 160, 230)) if imported else ((58, 48, 74), (190, 140, 235))
    im = Image.new("RGB", (width, height), bg)
    d = ImageDraw.Draw(im)
    u = max(1, min(width, height * 4 // 3) / 200)       # scale unit
    # icon: a framed landscape (sky line, hills) - "a stage"
    iw, ih = int(64 * u), int(40 * u)
    x0, y0 = (width - iw) // 2, int(height * 0.14)
    lw = max(2, int(2.5 * u))
    d.rectangle((x0, y0, x0 + iw, y0 + ih), outline=accent, width=lw)
    d.polygon([(x0 + lw, y0 + ih - lw), (x0 + iw * 0.35, y0 + ih * 0.45),
               (x0 + iw * 0.55, y0 + ih * 0.7), (x0 + iw * 0.75, y0 + ih * 0.35),
               (x0 + iw - lw, y0 + ih - lw)], fill=accent)
    r = int(5 * u)
    d.ellipse((x0 + iw * 0.2 - r, y0 + ih * 0.3 - r, x0 + iw * 0.2 + r, y0 + ih * 0.3 + r),
              fill=accent)

    def centered(text, y, font, fill):
        while d.textlength(text, font=font) > width - 12 * u and len(text) > 4:
            text = text[:-2].rstrip() + "…" if not text.endswith("…") else text[:-3] + "…"
        tw = d.textlength(text, font=font)
        d.text(((width - tw) / 2, y), text, font=font, fill=fill)

    label = "IMPORTED STAGE" if imported else "YOUR OWN STAGE"
    centered(label, y0 + ih + 8 * u, _font(max(9, int(15 * u)), True), accent)
    centered(variant.get("name", ""), y0 + ih + 30 * u, _font(max(8, int(13 * u))),
             (235, 235, 240))
    key = variant.get("key", "")
    slot = variant.get("from_slot") or (key.split("_")[1] if key.startswith("u_") else "")
    where = ("Training" if slot in ("XX", TRAINING) else f"STG {slot}") if slot else ""
    if imported:
        where += " only - from your game file"
    elif slot == "XX":
        where = "Training (any slot it fits with cross-slot on)"
    centered(where, y0 + ih + 50 * u, _font(max(8, int(11 * u))), (170, 175, 190))
    return im
