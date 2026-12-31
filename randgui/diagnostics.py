"""Detailed diagnostics (Settings > Detailed diagnostics, off by default).

report() builds a plain-text profile of the install for troubleshooting:
the app, Windows, the Steam game (build id from its appmanifest), the game
folder (other mod tools, proxy DLLs, extra .arc files), game_50.arc itself
(ARC header, IBIS/AFS layout, every entry that differs from stock with its
size and position deltas), the backup, what the app last wrote, and the
user's custom content. Read only: it never writes the game or goes online.
"""
import hashlib
import json
import os
import platform
import struct
import sys
import time

import config

STOCK_ROM_MD5 = "783b25eee281e18b8719a0747a97ea3c"
STOCK_FIRST_OFFSET = 0x80000
ALIGN = 0x800
# DLL names commonly used as proxy loaders by game mods / overlays.
PROXY_DLLS = ("dinput8.dll", "xinput1_3.dll", "xinput1_4.dll", "xinput9_1_0.dll",
              "d3d11.dll", "dxgi.dll", "d3d9.dll", "version.dll", "winmm.dll",
              "winhttp.dll", "dsound.dll", "steam_api64.dll")


def _md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _when(path):
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(path)))
    except OSError:
        return "?"


def _safe(fn, out, title):
    out.append("")
    out.append(f"== {title} ==")
    try:
        fn(out)
    except Exception as e:                     # one broken section never stops the rest
        out.append(f"  (couldn't read: {type(e).__name__}: {e})")


# ------------------------------------------------------------------ sections
def _app(out):
    out.append(f"  MvC2 Randomizer {config.VERSION}  (frozen exe: {getattr(sys, 'frozen', False)})")
    exe = sys.executable if getattr(sys, "frozen", False) else None
    if exe and os.path.exists(exe):
        out.append(f"  exe: {exe}  {os.path.getsize(exe):,} B  md5 {_md5_file(exe)}")
    out.append(f"  app folder: {config.ROOT}")
    out.append(f"  Python {platform.python_version()}  Windows {platform.platform()}")
    out.append(f"  time: {time.strftime('%Y-%m-%d %H:%M:%S %z')}")


def _steam_manifest(root):
    """(appmanifest path, {key: value}) for the game, or (None, {})."""
    lib = os.path.dirname(os.path.dirname(os.path.normpath(root)))   # ...\steamapps
    p = os.path.join(lib, f"appmanifest_{config.APPID}.acf")
    if not os.path.exists(p):
        return None, {}
    import re
    txt = open(p, encoding="utf-8", errors="replace").read()
    keys = ("buildid", "LastUpdated", "SizeOnDisk", "StateFlags", "installdir",
            "TargetBuildID", "UpdateResult")
    vals = {}
    for k in keys:
        m = re.search(r'"%s"\s+"([^"]*)"' % k, txt)
        if m:
            vals[k] = m.group(1)
    return p, vals


def _game(out):
    root = config.game_root()
    out.append(f"  game folder: {root}")
    if os.path.exists(config.GAME_OVERRIDE):
        out.append(f"  (set by hand in {config.GAME_OVERRIDE})")
    if not root:
        return
    p, vals = _steam_manifest(root)
    if p:
        if vals.get("LastUpdated", "").isdigit():
            vals["LastUpdated"] += time.strftime(
                " (%Y-%m-%d)", time.localtime(int(vals["LastUpdated"])))
        out.append("  Steam: " + ", ".join(f"{k} {v}" for k, v in vals.items()))
    else:
        out.append("  Steam appmanifest not found (non-Steam copy or another library layout)")
    try:
        import steamcfg
        lo = steamcfg.launch_option_set()
        out.append(f"  randomizer launch option set in Steam: {lo}")
    except Exception:
        pass
    # files beside the game exe: proxy DLLs and other mod tools
    tops = sorted(os.listdir(root))
    out.append(f"  top-level: {', '.join(tops)}")
    for base in (root, os.path.join(root, "nativeDX11x64")):
        if not os.path.isdir(base):
            continue
        for n in sorted(os.listdir(base)):
            if n.lower() in PROXY_DLLS:
                fp = os.path.join(base, n)
                out.append(f"  ! possible mod loader DLL: {fp}  {os.path.getsize(fp):,} B  {_when(fp)}")
    arcdir = os.path.join(root, "nativeDX11x64", "arc", "pc")
    if os.path.isdir(arcdir):
        out.append(f"  {arcdir}:")
        for n in sorted(os.listdir(arcdir)):
            fp = os.path.join(arcdir, n)
            if os.path.isdir(fp):
                cnt = sum(len(fs) for _, _, fs in os.walk(fp))
                out.append(f"    [dir] {n}  ({cnt} files)")
            else:
                out.append(f"    {n}  {os.path.getsize(fp):,} B  {_when(fp)}")


def _arc_header(arc, out):
    with open(arc, "rb") as f:
        h = f.read(0x60)
    out.append(f"  ARC magic {h[:4]!r} version {struct.unpack_from('<H', h, 4)[0]} "
               f"files {struct.unpack_from('<H', h, 6)[0]}")
    name = h[8:72].split(b"\0")[0]
    th, csz, flags, doff = struct.unpack_from("<IIII", h, 72)
    out.append(f"  entry {name!r} type 0x{th:08X} compressed {csz:,} B "
               f"flags 0x{flags >> 29:X} size {flags & 0x1FFFFFFF:,} B data at 0x{doff:X}")
    end = doff + csz
    size = os.path.getsize(arc)
    if end != size:
        out.append(f"  ! file is {size:,} B but the header says the data ends at {end:,} B")


def _category(i, ai, pal=()):
    from mvc2_data import stages as S
    from mvc2_data.gamecheck import SLOT_NAMES
    first = S.STG_FIRST_INDEX
    if first <= i < first + 2 * len(S.STAGE_SLOTS):
        slot = S.STAGE_SLOTS[(i - first) // 2]
        return f"stage {slot} {SLOT_NAMES.get(slot, '')} {'POL' if (i - first) % 2 == 0 else 'TEX'}"
    if i in ai:
        return "CPU AI"
    if i in pal:
        return "palettes " + ", ".join(sorted(pal[i]))[:40]
    return ""


def _layout(rom, out):
    from mvc2_data import stages as S
    from mvc2_data.gamecheck import load_stock_entries, _ai_indices
    stock = load_stock_entries()
    out.append(f"  ROM {len(rom):,} B (stock {S_EXPECTED():,})  md5 {hashlib.md5(rom).hexdigest()}"
               + ("  = STOCK" if hashlib.md5(rom).hexdigest() == STOCK_ROM_MD5 else ""))
    out.append(f"  IBIS magic {bytes(rom[:4])!r}, size field {struct.unpack_from('<I', rom, 12)[0]:,} "
               f"(ROM - 0x40 = {len(rom) - 0x40:,})")
    toc = S.parse_toc(rom)
    n = len(toc)
    out.append(f"  AFS entries {n} (stock {stock['count']}), first at 0x{toc[0][0]:X} "
               f"(stock 0x{STOCK_FIRST_OFFSET:X})")
    # stock positions follow from the stock sizes (0x800-aligned, TOC order)
    soff, at = [], STOCK_FIRST_OFFSET
    for s in stock["size"]:
        soff.append(at)
        at = (at + s + ALIGN - 1) & ~(ALIGN - 1)
    bad_align = [i for i, (o, s) in enumerate(toc) if o % ALIGN]
    if bad_align:
        out.append(f"  ! {len(bad_align)} entries not 0x800-aligned: {bad_align[:20]}")
    order = [i for i in range(n - 1) if toc[i + 1][0] < toc[i][0] + toc[i][1]]
    if order:
        out.append(f"  ! {len(order)} entries overlap the next one: {order[:20]}")
    past = [i for i, (o, s) in enumerate(toc) if S.AFS_BASE + o + s > len(rom)]
    if past:
        out.append(f"  ! {len(past)} entries run past the end of the ROM: {past[:20]}")
    shifted = [i for i in range(min(n, stock["count"])) if toc[i][0] != soff[i]]
    if shifted:
        out.append(f"  layout differs from stock from entry {shifted[0]} on "
                   f"({len(shifted)} entries sit somewhere else)")
    else:
        out.append("  layout: every entry at its stock position")
    ai = set(_ai_indices())
    from mvc2_data.steam import STEAM_PALETTE_OFFSETS
    from mvc2_data.characters import CHARACTERS
    pal = {}
    for cid, start in STEAM_PALETTE_OFFSETS.items():
        for i, (o, s) in enumerate(toc):
            if S.AFS_BASE + o <= start < S.AFS_BASE + o + s:
                pal.setdefault(i, set()).add(CHARACTERS.get(cid, str(cid)))
                break
    rows = []
    for i in range(min(n, stock["count"])):
        o, s = toc[i]
        if hashlib.md5(rom[S.AFS_BASE + o:S.AFS_BASE + o + s]).hexdigest() != stock["md5"][i]:
            rows.append((i, s, stock["size"][i], o - soff[i]))
    out.append(f"  {len(rows)} entries differ from stock (index, what, size stock -> now, "
               "position shift from stock)")
    for i, s, ss, d in rows:
        out.append(f"    {i:4d} {_category(i, ai, pal):34s} {ss:>9,} -> {s:>9,} ({s - ss:+,})"
                   f"  shift {d:+,}")
    if n > stock["count"]:
        out.append(f"  ! {n - stock['count']} extra entries beyond stock")


def S_EXPECTED():
    from mvc2_data.steam import EXPECTED_ROM_SIZE
    return EXPECTED_ROM_SIZE


def _arc(out):
    arc = config.game_arc()
    if not arc or not os.path.exists(arc):
        out.append("  game_50.arc not found")
        return
    out.append(f"  {arc}  {os.path.getsize(arc):,} B  modified {_when(arc)}  md5 {_md5_file(arc)}")
    _arc_header(arc, out)
    from mvc2_data import steam
    rom = steam.read_arc(arc)
    _layout(rom, out)
    from mvc2_data import gamecheck as G
    rep = G.check(rom)
    for k, v in G.summary_lines(rep):
        if v:
            out.append(f"  check {k}: {v}")
    if rep.get("other"):
        out.append(f"  other changed entries: {rep['other'][:60]}")
    # did someone overwrite what we wrote last?
    try:
        from mvc2_data import stages as S
        st = json.load(open(config.STAGE_STATE, encoding="utf-8"))
        toc = S.parse_toc(rom)
        lost = [k for k, h in (st.get("written") or {}).items()
                if isinstance(h, str) and k.isdigit() and int(k) < len(toc)
                and S.entry_hash(rom, int(k), toc) != h]
        if lost:
            out.append(f"  ! stage entries the app wrote that are now different: {lost[:30]}")
    except Exception:
        pass


def _backup(out):
    b = config.BACKUP_ARC
    if not os.path.exists(b):
        out.append("  no backup")
        return
    out.append(f"  {b}  {os.path.getsize(b):,} B  {_when(b)}  md5 {_md5_file(b)}")
    try:
        info = json.load(open(config.BACKUP_JSON, encoding="utf-8"))
        out.append("  " + json.dumps({k: v for k, v in info.items() if k != "report"}))
    except Exception:
        pass
    from mvc2_data import steam
    rom = steam.read_arc(b)
    md = hashlib.md5(rom).hexdigest()
    out.append(f"  backup ROM {len(rom):,} B md5 {md}{'  = STOCK' if md == STOCK_ROM_MD5 else ''}")


def _content(out):
    def count(d, ext):
        n = 0
        if os.path.isdir(d):
            for _, _, fs in os.walk(d):
                n += sum(1 for f in fs if f.lower().endswith(ext))
        return n
    out.append(f"  gallery: {count(config.SKINS, '.png'):,} palette sheets, "
               f"{count(config.STAGES, '.bin'):,} stage files")
    if os.path.exists(config.GALLERY_VERSION_JSON):
        out.append("  gallery version: " + open(config.GALLERY_VERSION_JSON, encoding="utf-8").read().strip()[:300])
    cs = os.path.join(config.CUSTOM, "skins")
    if os.path.isdir(cs):
        per = {d: count(os.path.join(cs, d), ".png") for d in sorted(os.listdir(cs))}
        per = {k: v for k, v in per.items() if v}
        out.append(f"  custom palettes: {sum(per.values())} in {len(per)} characters"
                   + (": " + ", ".join(f"{k} {v}" for k, v in per.items()) if per else ""))
    cst = os.path.join(config.CUSTOM, "stages")
    if os.path.isdir(cst):
        fs = sorted(f for f in os.listdir(cst) if f.lower().endswith(".bin"))
        out.append(f"  custom stage files: {len(fs)}")
        for f in fs[:200]:
            fp = os.path.join(cst, f)
            out.append(f"    {f}  {os.path.getsize(fp):,} B  md5 {_md5_file(fp)[:12]}")
    cf = os.path.join(config.CUSTOM, "fx")
    if os.path.isdir(cf):
        out.append(f"  custom fx files: {len(os.listdir(cf))}")


def report():
    out = ["MvC2 Randomizer - detailed diagnostics",
           "(read only: nothing in the game was changed to make this)"]
    _safe(_app, out, "App")
    _safe(_game, out, "Game install")
    _safe(_arc, out, "game_50.arc")
    _safe(_backup, out, "Backup")
    _safe(_content, out, "Content")
    return "\n".join(out) + "\n"
