#!/usr/bin/env python3
"""
MvC2 Steam Randomizer

Randomizes character palettes in the Steam version of Marvel vs. Capcom 2
using skin PNGs from a curated collection. Each game launch gets a fresh
set of random color schemes across all characters and buttons.

Usage:
    python mvc2_randomizer.py --skins ./skins --game "C:/path/to/game"
    python mvc2_randomizer.py --restore
    python mvc2_randomizer.py --gallery-download --skins ./skins

Use launch.bat as a Steam launch option for auto-randomize on every play.
See README.md for Steam setup instructions.
"""

import argparse
import hashlib
import io
import json
import os
import random
import re
import struct
import sys
import zipfile
import zlib

from PIL import Image

from mvc2_data.characters import (
    CHARACTERS, BUTTON_NAMES, PLAYABLE_CHARS,
    EXTRA_BODY_BUTTON_SLOTS, EXTRAS_BODY_ENTRIES, EXTRAS_SLOT_ENTRIES,
    NON_TRAIL_SLOTS,
    palette_rows, palette_slot_map, safe_name,
)
from mvc2_data.steam import (
    read_arc, write_arc, validate_rom,
    read_palette, write_palette, write_palette_at, palette_offset,
    adjust_luminance, TOTAL_PALETTE_COUNT, STEAM_PALETTE_OFFSETS,
    load_vanilla_palettes,
)
from mvc2_data.fx import apply_fx, restore_entries, load_fx_targets, FX_MODES

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
# Loose settings/verdict/log/state files live together under data/ to keep
# the app folder tidy; content folders stay at the top level. The GUI points
# STATE_DIR (and the paths below) at the app's own data dir; the reads that
# derive from STATE_DIR at call time (verdicts) honour that override.
STATE_DIR = os.path.join(SCRIPT_DIR, "data")
DEFAULT_CONFIG = os.path.join(STATE_DIR, "randomizer_config.json")
DEFAULT_SKINS = os.path.join(SCRIPT_DIR, "skins")
DEFAULT_STAGES = os.path.join(SCRIPT_DIR, "stages")
STAGE_VERDICTS = os.path.join(STATE_DIR, "stage_verdicts.json")
STAGE_STATE = os.path.join(STATE_DIR, "stage_state.json")
STAGE_LOCKS = os.path.join(STATE_DIR, "stage_locks.json")
# Named stage playlists ({"playlists": {name: [key, ...]}}); config key
# "stage_playlist" picks the one Randomize draws from.
STAGE_PLAYLISTS = os.path.join(STATE_DIR, "stage_playlists.json")
# User-owned drop-in content; gallery downloads never touch this tree.
CUSTOM_DIR = os.path.join(SCRIPT_DIR, "custom")
# Curated verdict mixes downloaded with the gallery.
PRESETS_DIR = os.path.join(SCRIPT_DIR, "presets")
LAST_RUN_LOG = os.path.join(STATE_DIR, "last_run.txt")
# Tracks what this tool wrote so external edits (e.g. PalMod) can be detected
# and protected instead of overwritten. See load_palette_state().
PALETTE_STATE = os.path.join(STATE_DIR, "palette_state.json")
# Per-sheet FX on/off overrides written by the GUI FX tab ({sheet_id: bool});
# absent id falls back to the sheet's default_on in fx_targets.json.
FX_STATE = os.path.join(STATE_DIR, "fx_state.json")
# Per-palette pinned FX settings ({sheet_id: {mode, base?, seed?}}) from the FX
# tab's lock control; these win over the global fx_mode.
FX_LOCKS = os.path.join(STATE_DIR, "fx_locks.json")
# Record of the ROM entries the last FX run wrote ({uid: [entry,...]}), so the
# next run can revert them to vanilla before re-applying (or leaving FX off).
FX_APPLIED = os.path.join(STATE_DIR, "fx_applied.json")
# Which Arcade AI files this tool installed ({afs_idx: md5}), so a newer pack
# version replaces ours instead of being mistaken for another mod.
ARCADE_AI_STATE = os.path.join(STATE_DIR, "arcade_ai_installed.json")
ARC_FILENAME = "game_50.arc"
ARC_SUBPATH = os.path.join("arc", "pc", ARC_FILENAME)

# Default Steam install path
DEFAULT_STEAM_PATH = os.path.join(
    "C:\\", "Program Files (x86)", "Steam", "steamapps", "common",
    "MARVEL vs. CAPCOM Fighting Collection", "nativeDX11x64",
)

# GitHub skins download
SKINS_REPO_ZIP = "https://github.com/karttoon/mvc2-skins/archive/refs/heads/master.zip"
SKINS_ZIP_PREFIX = "mvc2-skins-master/skins/"
STAGE_BINS_ZIP_PREFIX = "mvc2-skins-master/stage-textures/"
STAGE_MEDIA_ZIP_PREFIX = "mvc2-skins-master/stages/"
PRESETS_ZIP_PREFIX = "mvc2-skins-master/presets/"

# Folder name → character ID (1:1 mapping via safe_name)
FOLDER_TO_CHAR_ID = {}
for _cid in PLAYABLE_CHARS:
    _sn = safe_name(CHARACTERS[_cid])
    FOLDER_TO_CHAR_ID[_sn] = _cid

# Reverse: char_id → folder name
CHAR_ID_TO_FOLDER = {v: k for k, v in FOLDER_TO_CHAR_ID.items()}


DEFAULT_CONFIG_CONTENT = {
    "skins_path": None,
    "game_path": None,
    "seed": None,
    "randomize_palettes": True,
    "randomize_stages": True,
    "randomize_fx": True,
    "include_unreviewed": True,
    "distribute_ports": True,
    "stage_effects": True,
    "stage_effects_off": [],
    "stage_playlist": None,
    "fx_mode": "Default",
    "fx_chaos_seed": 0,
    "fx_gradient": "Normal",
    "fx_neon_color": "Auto",
    "detailed_diagnostics": False,
}

CONFIG_DESCRIPTIONS = {
    "skins_path": "Path to skins folder (null = ./skins next to this script)",
    "game_path": "Game install directory (null = default Steam path)",
    "seed": "Fixed random seed for reproducible results (null = random each run)",
    "randomize_palettes": "Randomize character palettes each run (false = leave them as they are)",
    "randomize_stages": "Randomize stages each run (needs stage data downloaded)",
    "randomize_fx": "Recolor effect palettes each run (false = leave them as they are)",
    "include_unreviewed": "Randomize using kept AND unreviewed items (false = only kept)",
    "distribute_ports": "Merge ported/custom stages into any slot, not just Training",
    "stage_effects": "Keep a slot's own animated effect (snow, bats, rats, vulture) on ported stages",
    "stage_effects_off": "Stage slots whose effect is turned off (Locks tab icons), e.g. [\"0E\"]",
    "stage_playlist": "Stage playlist name to randomize from (null = all kept stages)",
    "fx_mode": "Effect-palette recolor mode: " + "/".join(FX_MODES),
    "fx_chaos_seed": "Reroll index for Chaos FX mode (bump for a different random set)",
    "fx_gradient": "FX gradient boost (keeps shading readable): Off/Normal/Strong",
    "fx_neon_color": "Neon FX tube color: Auto/Pink/Blue/Lime/Yellow/Orange/Purple/Red",
    "detailed_diagnostics": "Profile the install (game file layout, other mod tools, custom content) on each Apply and in Save support info",
}

DEFAULT_LOCKS = os.path.join(STATE_DIR, "palette_locks.txt")


def generate_default_config(config_path):
    """Create a default config file with descriptive comments."""
    lines = ["{"]
    keys = list(DEFAULT_CONFIG_CONTENT.keys())
    for i, key in enumerate(keys):
        val = DEFAULT_CONFIG_CONTENT[key]
        val_str = json.dumps(val)
        comma = "," if i < len(keys) - 1 else ""
        desc = CONFIG_DESCRIPTIONS.get(key, "")
        lines.append(f'    "_{key}_comment": {json.dumps(desc)},')
        lines.append(f'    "{key}": {val_str}{comma}')
    lines.append("}")
    with open(config_path, "w") as f:
        f.write("\n".join(lines) + "\n")


def load_config(config_path):
    """Load JSON config file, creating a default one if it doesn't exist."""
    if not os.path.isfile(config_path):
        if config_path == DEFAULT_CONFIG:
            generate_default_config(config_path)
            print(f"Created default config: {config_path}")
            print("  Edit this file to customize settings.\n")
        return {}
    # utf-8-sig tolerates a UTF-8 BOM (Notepad and PowerShell redirection add one),
    # which plain json.loads would reject as "Expecting value" at char 0.
    with open(config_path, "r", encoding="utf-8-sig") as f:
        raw = f.read()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        lines = raw.splitlines()
        print(f"\nError: Invalid JSON in config file: {config_path}")
        print(f"  {e.msg} at line {e.lineno}, column {e.colno}\n")
        if 1 <= e.lineno <= len(lines):
            problem_line = lines[e.lineno - 1]
            print(f"  Problem line: {problem_line.strip()}")
            print()
        print("  Common fixes:")
        print('    - Wrap path values in double quotes: "game_path": "C:/Games/MvC2"')
        print("    - Use forward slashes in paths:      C:/Games  not  C:\\Games")
        print("    - Don't add a comma after the last value before }")
        print(f"\n  You can delete {config_path} and re-run to regenerate it.\n")
        raise SystemExit(1)
    return {k: v for k, v in data.items() if not k.startswith("_")}


def generate_skin_locks(locks_path):
    """Create skin_locks.txt with every character and button set to null."""
    lines = [
        "# MvC2 Randomizer - Skin Locks",
        "#",
        "# Each line is: Character_Name BUTTON=filename.png",
        "# Set a filename to lock that skin to that button slot.",
        "# Leave as \"null\" to randomize that slot each run.",
        "#",
        "# Filenames are case-insensitive and matched from the character's",
        "# skins folder. The character folder names listed here are the exact",
        "# folder names expected in your skins directory.",
        "#",
        "# Example:",
        "#   Akuma LP=Akuma_abc12345_cool-skin.png",
        "#   Akuma HP=Akuma_9bc20b73_AccurateMix.png",
        "#   Storm A1=null",
        "#",
        "",
    ]
    folders = sorted(CHAR_ID_TO_FOLDER.values(), key=str.lower)
    for folder in folders:
        for btn_name in BUTTON_NAMES:
            lines.append(f"{folder} {btn_name}=null")
        lines.append("")
    with open(locks_path, "w") as f:
        f.write("\n".join(lines))


def load_skin_locks(locks_path):
    """Load skin_locks.txt, creating it if it doesn't exist.

    Returns dict: {(folder_name, button_name): filename_or_none}
    """
    if not os.path.isfile(locks_path):
        generate_skin_locks(locks_path)
        print(f"Created skin locks: {locks_path}")
        print("  Edit this file to lock specific skins to button slots.\n")

    locks = {}
    with open(locks_path, "r") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            # Format: "Character_Name BUTTON=value"
            if "=" not in line:
                continue
            left, value = line.split("=", 1)
            left = left.strip()
            value = value.strip()
            # Split "Character_Name BUTTON" on last space
            parts = left.rsplit(" ", 1)
            if len(parts) != 2:
                continue
            folder, btn = parts
            btn_upper = btn.upper()
            if btn_upper not in BUTTON_NAMES:
                continue
            if value.lower() == "null" or not value:
                locks[(folder, btn_upper)] = None
            else:
                locks[(folder, btn_upper)] = value
    return locks


def resolve_character(query):
    """Resolve a character name from user input.

    Returns (char_id, canonical_name) or (None, error_message).
    Accepts: proper name, safe_name, or folder name (case-insensitive,
    separators ignored). On failure, suggests characters starting with
    the same first letter.
    """
    # Compare letters/digits only, so folder names (Wolverine_Bone_Claw) match
    # proper names with punctuation (Wolverine (Bone Claw)).
    q = re.sub(r"[^a-z0-9]", "", query.lower())

    # Build lookup table
    candidates = []
    for cid in PLAYABLE_CHARS:
        name = CHARACTERS[cid]
        norm = re.sub(r"[^a-z0-9]", "", name.lower())
        candidates.append((cid, name, norm))

    # Exact match (case-insensitive, ignoring separators)
    for cid, name, norm in candidates:
        if q == norm:
            return cid, name

    # No match — suggest by first letter
    first = q[0] if q else ""
    suggestions = [name for _, name, norm in candidates if norm.startswith(first)]

    msg = f"Unknown character \"{query}\"."
    if suggestions:
        msg += f"\n  Characters starting with '{first.upper()}': {', '.join(suggestions)}"
    msg += "\n  Use --list-characters to see all valid names."
    return None, msg


def list_characters():
    """Print all valid character names."""
    print("Valid character names (56 playable):")
    print("-" * 50)
    for cid in PLAYABLE_CHARS:
        name = CHARACTERS[cid]
        sname = safe_name(name)
        if sname != name.replace(" ", "_").replace(".", ""):
            print(f"  {name:<25} (also: {sname})")
        else:
            print(f"  {name}")
    print()
    print("Names are case-insensitive. Spaces, hyphens, and")
    print("underscores are interchangeable (e.g. \"doctor doom\",")
    print("\"Doctor_Doom\", \"doctordoom\" all work).")


def find_arc(game_path):
    """Locate game_50.arc within a game directory."""
    arc = os.path.join(game_path, ARC_SUBPATH)
    if os.path.isfile(arc):
        return arc
    # Maybe they pointed directly at the nativeDX11x64 dir or arc/pc dir
    for candidate in [
        os.path.join(game_path, ARC_FILENAME),
        os.path.join(game_path, "pc", ARC_FILENAME),
    ]:
        if os.path.isfile(candidate):
            return candidate
    return None


def extract_png_palette(filepath):
    """Extract palette colors from an indexed PNG skin.

    Returns a flat list of (R, G, B) tuples — 16 per palette row.
    For multi-row characters, the PNG contains indices 0-N*16 with
    colors stored consecutively in the palette.

    Handles PNGs with shifted palette indices (e.g. colors at 240-255
    instead of 0-15) by detecting all-black body palette and remapping
    from the actually-used indices.
    """
    img = Image.open(filepath)
    if img.mode != "P":
        img = img.convert("P", palette=Image.ADAPTIVE, colors=16)

    raw_palette = img.getpalette()
    if not raw_palette:
        return None

    n_colors = len(raw_palette) // 3

    # Check for shifted palette: body indices 1-15 all black but pixels
    # use higher indices. This happens with some PNGs saved by external
    # tools that place colors at the end of a 256-entry palette.
    pixels = img.getdata()
    max_idx = max(pixels) if pixels else 0
    body_all_black = (n_colors >= 16 and max_idx > 15 and
                      all(raw_palette[i * 3] == 0 and
                          raw_palette[i * 3 + 1] == 0 and
                          raw_palette[i * 3 + 2] == 0
                          for i in range(1, 16)))

    if body_all_black:
        # Remap: extract colors from the indices pixels actually use
        used = sorted(set(pixels) - {0})
        colors = [(0, 0, 0)]  # index 0 = transparent
        for idx in used:
            if idx < n_colors:
                i = idx
                colors.append((raw_palette[i * 3], raw_palette[i * 3 + 1],
                                raw_palette[i * 3 + 2]))
            else:
                colors.append((0, 0, 0))
        img.close()
        return colors

    # Normal path: sequential palette
    colors = []
    for i in range(n_colors):
        colors.append((raw_palette[i * 3], raw_palette[i * 3 + 1],
                        raw_palette[i * 3 + 2]))

    img.close()
    return colors


def assign_skins(png_files, num_buttons=6):
    """Pick skins for button slots via shuffle.

    Returns up to num_buttons filenames with no repeats. If fewer skins than
    buttons exist, only that many are returned — the caller restores vanilla
    first, so the leftover buttons keep their stock palettes instead of
    duplicating the small pool.
    """
    pool = list(png_files)
    random.shuffle(pool)
    return pool[:num_buttons]


_VANILLA = None


def _restore_stock_slot(rom, char_id, button_idx, slot):
    """Write the stock colors back into one per-button slot (undoes older
    versions that copied the body palette over an effect there)."""
    global _VANILLA
    if _VANILLA is None:
        try:
            _VANILLA = load_vanilla_palettes()
        except Exception:
            _VANILLA = {}
    block = _VANILLA.get(char_id)
    if not block:
        return
    e = (button_idx * 8 + slot) * 32
    off = palette_offset(char_id, button_idx, slot)
    rom[off:off + 32] = block[e:e + 32]


def apply_skin(rom, char_id, button_idx, skin_path):
    """Read a skin PNG and write its palette(s) into the ROM.

    Writes the mapped palette rows (body slot 0 + accessory slots for
    multi-row characters) plus super trail slots 6-7 with the body palette.
    Where 6-7 are real effects instead of trails (NON_TRAIL_SLOTS, e.g. Ruby
    Heart's barrel) they're set back to stock. Does not touch projectile/effect
    slots 1-5 or status effects.
    """
    colors = extract_png_palette(skin_path)
    if not colors:
        return False

    num_rows = palette_rows(char_id)
    slot_map = palette_slot_map(char_id)

    # Extract body palette (row 0) for reuse
    body_colors = colors[0:16]
    while len(body_colors) < 16:
        body_colors.append((0, 0, 0))

    for row in range(num_rows):
        start = row * 16
        end = start + 16
        row_colors = colors[start:end]

        while len(row_colors) < 16:
            row_colors.append((0, 0, 0))

        slot = slot_map[row]
        write_palette(rom, char_id, button_idx, slot, row_colors)

    # Write body palette to super trail slots (6-7) if not already used
    # These are "A-Groove/Super trail light/dark" — used for afterimages
    for trail_slot in (6, 7):
        if trail_slot in slot_map:
            continue
        if trail_slot in NON_TRAIL_SLOTS.get(char_id, ()):
            _restore_stock_slot(rom, char_id, button_idx, trail_slot)
        else:
            write_palette(rom, char_id, button_idx, trail_slot, body_colors)

    # Write body palette to character-specific extra body slots
    # (e.g., Colossus slot 3 = Stance Frame, Silver Samurai slot 1 = Shadow)
    for extra_slot in EXTRA_BODY_BUTTON_SLOTS.get(char_id, ()):
        if extra_slot not in slot_map:
            write_palette(rom, char_id, button_idx, extra_slot, body_colors)

    return True




def apply_body_extras(rom, cid):
    """Write the palette entries derived from a character's body palettes
    (EXTRAS_BODY_ENTRIES animation frames, EXTRAS_SLOT_ENTRIES like rockets),
    after skins were applied."""
    if cid in EXTRAS_BODY_ENTRIES:
        btn_body_cache = {}
        lum_cache = {}
        for entry in EXTRAS_BODY_ENTRIES[cid]:
            entry_idx, btn_idx = entry[0], entry[1]
            lum = entry[2] if len(entry) > 2 else None
            # Shared entries (btn_idx=None) use LP (button 0) body palette
            pal_btn = btn_idx if btn_idx is not None else 0
            if pal_btn not in btn_body_cache:
                btn_body_cache[pal_btn] = read_palette(rom, cid, pal_btn, 0)
            colors = btn_body_cache[pal_btn]
            if lum:
                cache_key = (pal_btn, lum)
                if cache_key not in lum_cache:
                    lum_cache[cache_key] = adjust_luminance(colors, lum)
                colors = lum_cache[cache_key]
            write_palette_at(rom, cid, entry_idx, colors)
    if cid in EXTRAS_SLOT_ENTRIES:
        slot_cache = {}
        for entry_idx, btn_idx, segments in EXTRAS_SLOT_ENTRIES[cid]:
            pal_btn = btn_idx if btn_idx is not None else 0
            colors = [(0, 0, 0)] * 16
            for seg_start, seg_end, src_slot in segments:
                key = (pal_btn, src_slot)
                if key not in slot_cache:
                    slot_cache[key] = read_palette(rom, cid, pal_btn, src_slot)
                colors[seg_start:seg_end] = slot_cache[key][seg_start:seg_end]
            write_palette_at(rom, cid, entry_idx, colors)


def custom_fx_path(cid):
    folder = CHAR_ID_TO_FOLDER.get(cid, safe_name(CHARACTERS[cid]))
    return os.path.join(CUSTOM_DIR, "fx", folder + ".json")


def load_custom_fx(cid):
    """{entry index: 32 raw bytes} of effect colours imported from a game file
    (custom/fx/<Character>.json), or {}."""
    try:
        with open(custom_fx_path(cid), encoding="utf-8") as f:
            d = json.load(f)
        out = {}
        for k, v in (d.get("entries") or {}).items():
            b = bytes.fromhex(v)
            if len(b) == 32:
                out[int(k)] = b
        return out
    except (OSError, ValueError, AttributeError):
        return {}


def apply_custom_fx(rom, cid):
    """Write imported effect colours over whatever skins/FX produced. Returns
    the number of entries written."""
    ent = load_custom_fx(cid)
    if not ent:
        return 0
    base = STEAM_PALETTE_OFFSETS[cid]
    n = TOTAL_PALETTE_COUNT[cid]
    for e, b in ent.items():
        if 0 <= e < n:
            rom[base + e * 32:base + e * 32 + 32] = b
    return len(ent)


# --------------------------------------------------------------------------
# Palette state: protecting external edits (e.g. PalMod)
#
# palette_state.json records a hash of each character's palette block as this
# tool last wrote it. On every run, a character whose block matches neither
# vanilla nor our last write must have been edited by something else - that
# character is "protected": skipped entirely (not randomized, not reset)
# until the user unlocks it or resets it to vanilla.
# --------------------------------------------------------------------------

def load_palette_state():
    state = {}
    try:
        if os.path.isfile(PALETTE_STATE):
            with open(PALETTE_STATE, "r") as f:
                state = json.load(f)
    except Exception:
        state = {}
    state.setdefault("written", {})     # folder -> hash we last wrote
    state.setdefault("protected", [])   # folders with detected external edits
    state.setdefault("notified", [])    # protections the GUI already announced
    return state


def save_palette_state(state):
    with open(PALETTE_STATE, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)


def block_hash(rom, cid):
    """Hash of one character's palette block in the ROM."""
    start = STEAM_PALETTE_OFFSETS[cid]
    n = TOTAL_PALETTE_COUNT[cid] * 32
    return hashlib.sha1(bytes(rom[start:start + n])).hexdigest()


def vanilla_hashes(vanilla):
    return {cid: hashlib.sha1(bytes(block)).hexdigest()
            for cid, block in vanilla.items()}


def legacy_vanilla_hashes():
    """{cid: sha1} of the palette blocks that versions before 1.0.7 bundled as
    "vanilla". That data was taken from an already-modded game, so a character
    reset by an older version holds those blocks - they're the randomizer's own
    output, not someone else's edit, and must not trigger protection."""
    try:
        with open(LEGACY_VANILLA_HASHES_FILE, encoding="utf-8") as f:
            return {int(k): v for k, v in json.load(f).items()}
    except (OSError, ValueError):
        return {}


def reset_palettes(arc_path, char_id=None):
    """Reset character palettes to their stock (vanilla) values - one
    character if char_id is given, otherwise all of them.

    Uses the small bundled vanilla_palettes.bin - no per-user game_50.arc backup
    is needed, because the randomizer only ever changes palette bytes. Each
    character's palettes are a contiguous ROM block (STEAM_PALETTE_OFFSETS[cid]
    for TOTAL_PALETTE_COUNT[cid] * 32 bytes), written straight into the live arc.
    Everything else in the arc (stage mods, other edits) is left untouched.
    """
    try:
        vanilla = load_vanilla_palettes()
    except Exception as e:
        print(f"Error: bundled vanilla palette data unavailable ({e}).")
        return False
    targets = ({char_id: STEAM_PALETTE_OFFSETS[char_id]} if char_id is not None
               else STEAM_PALETTE_OFFSETS)
    who = CHARACTERS[char_id] if char_id is not None else "all characters"
    print(f"Resetting palettes to vanilla for {who} (other game data preserved)...")
    rom = read_arc(arc_path)          # live file - keeps non-palette changes
    validate_rom(rom)
    for cid, start in targets.items():
        block = vanilla[cid]
        rom[start:start + len(block)] = block
    write_arc(arc_path, rom)
    # Reset characters are vanilla again: clear their protection + write record.
    state = load_palette_state()
    for cid in targets:
        folder = CHAR_ID_TO_FOLDER.get(cid, safe_name(CHARACTERS[cid]))
        state["written"].pop(folder, None)
        if folder in state["protected"]:
            state["protected"].remove(folder)
        if folder in state["notified"]:
            state["notified"].remove(folder)
    save_palette_state(state)
    print(f"Reset palettes for {len(targets)} character(s).")
    return True


def unprotect_palettes(arc_path, char_id=None):
    """Allow the randomizer to overwrite protected characters again.

    Adopts each character's CURRENT palettes as if this tool wrote them, so
    the next run randomizes right over the external edits. One character if
    char_id is given, otherwise every currently-protected character.
    """
    state = load_palette_state()
    if char_id is not None:
        folders = [CHAR_ID_TO_FOLDER.get(char_id, safe_name(CHARACTERS[char_id]))]
    else:
        folders = list(state["protected"])
    if not folders:
        print("No protected characters - nothing to unlock.")
        return True
    rom = read_arc(arc_path)
    validate_rom(rom)
    folder_to_cid = {v: k for k, v in CHAR_ID_TO_FOLDER.items()}
    for folder in folders:
        cid = folder_to_cid.get(folder)
        if cid is None:
            continue
        state["written"][folder] = block_hash(rom, cid)
        if folder in state["protected"]:
            state["protected"].remove(folder)
        if folder in state["notified"]:
            state["notified"].remove(folder)
        print(f"Unlocked {folder} - next randomize may overwrite its palettes.")
    save_palette_state(state)
    return True


# --------------------------------------------------------------------------
# Stage randomization
#
# Stage payloads live in DEFAULT_STAGES (downloaded with the gallery):
# stages.json manifest + bins/*.BIN. Each of the 17 slots gets a pool of
# variants (default / author edit / community retextures); the training slot
# additionally gets every slot-agnostic "XX" stage (ports, originals). A roll
# writes TEX plus POL - the variant's own POL when it ships one, otherwise
# the slot's default POL so geometry from a previous roll never lingers.
# Protection mirrors palettes: a slot whose current content is neither
# pristine, a known gallery payload, nor what we last wrote is left alone.
# --------------------------------------------------------------------------

from mvc2_data import stages as stagelib

LEGACY_VANILLA_HASHES_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "mvc2_data",
    "legacy_vanilla_hashes.json")
VANILLA_STAGE_HASHES_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "mvc2_data", "vanilla_stage_hashes.json")


def load_stage_state():
    state = {}
    try:
        if os.path.isfile(STAGE_STATE):
            with open(STAGE_STATE, "r") as f:
                state = json.load(f)
    except Exception:
        state = {}
    state.setdefault("written", {})     # slot -> {"pol": md5, "tex": md5}
    state.setdefault("protected", [])   # slots with unrecognized content
    state.setdefault("notified", [])
    return state


def save_stage_state(state):
    with open(STAGE_STATE, "w") as f:
        json.dump(state, f, indent=1, sort_keys=True)


def load_stage_verdicts():
    """{variant_key: 'delete'} - variants excluded from the pool. Everything
    is in-pool by default; keys match bins stems (d_0B, m_00, c_04_68776038)."""
    try:
        if os.path.isfile(STAGE_VERDICTS):
            with open(STAGE_VERDICTS, "r") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def load_stage_locks():
    """{slot_id: variant_key} - slots pinned to one stage. A lock wins over
    the pool (even over an excluded variant)."""
    try:
        if os.path.isfile(STAGE_LOCKS):
            with open(STAGE_LOCKS, "r") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def load_stage_manifest(stages_dir):
    path = os.path.join(stages_dir, "stages.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def build_stage_pools(manifest, stages_dir):
    """{slot_id: [variant, ...]} - variant = dict(key, name, author, kind,
    tex, pol) with tex/pol as absolute paths (pol may be None). Only variants
    whose payload files exist on disk are included."""
    bins = os.path.join(stages_dir, "bins")

    def path_of(name):
        if not name:
            return None
        p = os.path.join(bins, name)
        return p if os.path.isfile(p) else None

    pools = {slot: [] for slot in stagelib.STAGE_SLOTS}
    training = pools[stagelib.TRAINING_SLOT]

    for e in manifest.get("stages", []):
        sid = e.get("id", "")
        name = e.get("n", sid)
        if sid in pools:
            dtex = path_of(f"d_{sid}_tex.BIN")
            if dtex:
                pools[sid].append({"key": f"d_{sid}", "name": f"{name} (default)",
                                   "author": "Capcom", "kind": "default",
                                   "tex": dtex, "pol": None})
            mtex = path_of(e.get("tex"))
            if mtex:
                pools[sid].append({"key": f"m_{sid}", "name": name,
                                   "author": e.get("author", "?"),
                                   "kind": "edit", "tex": mtex,
                                   "pol": path_of(f"m_{sid}_pol.BIN")})
        else:
            # slot-agnostic custom stage (e.g. CV/NeoCity) -> training pool;
            # 'port' marks it as mergeable into any animated slot too.
            mtex = path_of(e.get("tex"))
            if mtex:
                training.append({"key": f"m_{sid}", "name": name,
                                 "author": e.get("author", "?"),
                                 "kind": "original", "tex": mtex,
                                 "pol": path_of(f"m_{sid}_pol.BIN"),
                                 "game": e.get("game"), "port": True})

    for c in manifest.get("community", []):
        sid = c.get("stageId", "")
        tex = path_of(c.get("tex"))
        if not tex:
            continue
        variant = {"key": f"c_{sid}_{c.get('sub', '')}",
                   "name": c.get("name") or c.get("title") or c.get("sub", "?"),
                   "author": c.get("author", "?"),
                   "kind": c.get("kind", "retexture"),
                   "game": c.get("game"),
                   "tex": tex, "pol": path_of(c.get("pol"))}
        if sid in pools:
            pools[sid].append(variant)
        else:
            variant["port"] = True       # XX stage: mergeable into any slot
            training.append(variant)

    # Drop-in custom stages. Two recognized name forms:
    #   <slot|XX>_<Name>_<tex|pol>.BIN   (this app's convention)
    #   STG<slot><POL|TEX>.BIN           (game-native names from mod releases)
    # Anything else needs assignment in the app's Stage Gallery. XX (full
    # custom stages) require BOTH files and only ever enter the training pool
    # - cross-slot POL swaps crash the Steam collection - and a slot-named
    # variant whose TEX size doesn't match that slot is refused for the same
    # reason (a mislabeled full stage would crash the game).
    cdir = os.path.join(CUSTOM_DIR, "stages")
    # Stages imported from a game file (the app's Import) record where they
    # came from. Their bytes may be a merge already made for that one slot,
    # so they never move: no cross-slot distribution.
    try:
        with open(os.path.join(cdir, "imported.json"), encoding="utf-8") as fh:
            imported_bases = set(json.load(fh))
    except (OSError, ValueError):
        imported_bases = set()
    if os.path.isdir(cdir):
        groups = {}
        for f in sorted(os.listdir(cdir)):
            m = re.match(r"^(XX|[0-9A-F]{2})_(.+)_(tex|pol)\.BIN$", f, re.I)
            if m:
                slot, name, part = (m.group(1).upper(), m.group(2),
                                    m.group(3).lower())
            else:
                m = re.match(r"^STG(XX|[0-9A-F]{2})(POL|TEX)\.BIN$", f, re.I)
                if not m:
                    continue        # unrecognized: assigned via the app
                slot = m.group(1).upper()
                name, part = f"stg{slot.lower()}", m.group(2).lower()
            groups.setdefault((slot, name), {})[part] = os.path.join(cdir, f)
        for (slot, name), files in sorted(groups.items()):
            if "tex" not in files:
                print(f"  Warning: custom stage {slot}_{name} skipped - "
                      f"no tex file")
                continue
            variant = {"key": f"u_{slot}_{name}", "name": name,
                       "author": "you", "kind": "custom",
                       "tex": files["tex"], "pol": files.get("pol")}
            if f"{slot}_{name}" in imported_bases:
                variant["imported"] = True
            if slot == "XX":
                if not files.get("pol"):
                    print(f"  Warning: custom stage XX_{name} skipped - "
                          f"a full custom stage needs both pol and tex")
                    continue
                variant["port"] = True
                training.append(variant)
            elif slot in pools:
                pol = files.get("pol")
                if pol and is_pipeline_port(pol):
                    # raw single-model port + our marker -> repack+merge into
                    # this slot, pinned there (like an XX port, but one slot)
                    variant["port"] = True
                    pools[slot].append(variant)
                    continue
                if pol and (pol_model_count(pol) or 0) > 1:
                    # already a slot-shaped file (a merged/slot-ready drop-in or a
                    # full stage): inject POL+TEX byte-for-byte - no repack, no
                    # merge, no size check, since the POL carries the slot's own
                    # geometry. Re-merging it would grab the wrong model.
                    pools[slot].append(variant)
                    continue
                if pol:
                    # a slim single-model POL without our marker only works in
                    # Training; in an animated slot it crashes on load
                    print(f"  Warning: custom stage {slot}_{name} skipped - a "
                          f"slim single-model POL only works in Training (assign "
                          f"it there as a full custom stage)")
                    continue
                # TEX-only retexture: it reuses the stock POL, so the TEX must
                # match the slot's stock TEX size or it corrupts the stage.
                d_tex = os.path.join(bins, f"d_{slot}_tex.BIN")
                if (os.path.isfile(d_tex)
                        and os.path.getsize(files["tex"])
                        != os.path.getsize(d_tex)):
                    print(f"  Warning: custom stage {slot}_{name} skipped - "
                          f"TEX size doesn't fit slot {slot} (if it's a full "
                          f"custom stage, assign it to Training)")
                    continue
                pools[slot].append(variant)
            else:
                print(f"  Warning: custom stage {slot}_{name} skipped - "
                      f"unknown slot {slot}")
    return pools


def _file_md5(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


PORT_MESH_MARK = bytes.fromhex("fec0a148")   # 0x48A1C0FE - our stage builder's mesh marker


def pol_model_count(pol_path):
    """Model count from a POL header (u32 at offset 4), or None if unreadable."""
    try:
        with open(pol_path, "rb") as f:
            head = f.read(8)
        return struct.unpack("<I", head[4:8])[0]
    except (OSError, struct.error):
        return None


def is_pipeline_port(pol_path):
    """True if a POL is a RAW port from our stage builder - the only thing
    repack+merge should touch. Such a port has our mesh marker AND exactly ONE
    model. A file with the marker but MORE than one model is already a merged,
    slot-ready file (the slot's full model count); repacking it would feed a
    finished stage back in as raw art and grab the wrong model - so it stays out
    of the merge path and is injected byte-for-byte instead."""
    try:
        data = open(pol_path, "rb").read()
    except OSError:
        return False
    if PORT_MESH_MARK not in data:
        return False
    try:
        return struct.unpack("<I", data[4:8])[0] == 1
    except struct.error:
        return False


def port_as_is(p, stock_pol, stock_tex):
    """(pol, tex) of a port that fits this slot without a repack, else None.
    Repacking breaks tiled textures (CPS2_StageRE notes/30), so a port that
    already fits is merged as it is."""
    try:
        from mvc2_data import stagemerge
        pol = open(p["pol"], "rb").read()
        tex = open(p["tex"], "rb").read()
    except Exception:
        return None
    return (pol, tex) if stagemerge.raw_fits(pol, tex, stock_pol, stock_tex) else None


def repacked_port(pol_path, tex_path, cache_dir, max_tex=None):
    """Return a port's repacked (pol, tex) bytes, caching on disk by content
    hash (repack is the deterministic, numpy-heavy step). max_tex folds the
    atlases down to a slot's record limit (a distinct cached result per limit).
    Failures and empty results are cached negatively (a .bad marker) so a bad
    port is tried once, not once per slot. None on any failure."""
    try:
        raw_pol = open(pol_path, "rb").read()
        raw_tex = open(tex_path, "rb").read()
    except OSError:
        return None
    # "r2": repack keeps tiled textures native since 2026-10-23 - older cached
    # results (tiled floors packed into atlases) must not be reused
    h = hashlib.md5(b"r2" + raw_pol + raw_tex).hexdigest()[:16]
    suffix = f".t{max_tex}" if max_tex else ""       # per record-limit cache
    cp = os.path.join(cache_dir, h + suffix + ".pol")
    ct = os.path.join(cache_dir, h + suffix + ".tex")
    bad = os.path.join(cache_dir, h + suffix + ".bad")
    if os.path.isfile(bad):
        return None
    if os.path.isfile(cp) and os.path.isfile(ct):
        try:
            return open(cp, "rb").read(), open(ct, "rb").read()
        except OSError:
            pass
    try:
        from mvc2_data import stagemerge
        rp, rt = stagemerge.repack(raw_pol, raw_tex, max_tex=max_tex)
        if len(stagemerge.records(rp)) == 0 or not rt:
            raise ValueError("repack produced no atlases (not a build we can merge)")
    except Exception as e:
        try:
            os.makedirs(cache_dir, exist_ok=True)
            open(bad, "w").write(str(e))
        except OSError:
            pass
        return None
    try:
        os.makedirs(cache_dir, exist_ok=True)
        open(cp, "wb").write(rp)
        open(ct, "wb").write(rt)
    except OSError:
        pass
    return rp, rt


def stage_effect_slots(config):
    """Slots whose stock effect is kept over a merged port, from the config."""
    if not config.get("stage_effects", True):
        return set()
    try:
        from mvc2_data.stagemerge import stockfx
    except Exception:
        return set()
    off = {str(s).upper() for s in (config.get("stage_effects_off") or [])}
    return {s for s in stockfx.SLOT_EFFECT
            if s not in off and stockfx.slot_effect(s)}


def prepped_port(rp, rt, cache_dir):
    """A port made ready for a see-through stock effect on Steam (behind.py),
    cached by content hash like repacked_port. None on failure."""
    from mvc2_data.stagemerge import behind
    h = hashlib.md5(b"b%d:" % behind.VERSION + rp + rt).hexdigest()[:16]
    cp = os.path.join(cache_dir, h + ".behind.pol")
    bad = os.path.join(cache_dir, h + ".behind.bad")
    if os.path.isfile(bad):
        return None
    if os.path.isfile(cp):
        try:
            return open(cp, "rb").read()
        except OSError:
            pass
    try:
        print("  Snow: putting this stage's walls in order for Steam (first time "
              "only, can take up to a minute)...")
        out = behind.prep_port(rp, rt)
    except Exception as e:
        try:
            os.makedirs(cache_dir, exist_ok=True)
            open(bad, "w").write(str(e))
        except OSError:
            pass
        return None
    try:
        os.makedirs(cache_dir, exist_ok=True)
        open(cp, "wb").write(out)
    except OSError:
        pass
    return out


def _resolve_stage_payload(pick, slot, stock_pol, default_pol, fx_slots=(),
                           cache_dir=None):
    """(pol_bytes, tex_bytes, note) to write for a chosen variant. A cross-slot
    port (has '_repacked') is merged into the stock slot, keeping the slot's own
    stock effect when its slot is in fx_slots and the port leaves room (note
    says which, or why not); anything else is its own files (POL defaults to the
    slot's stock POL for a TEX-only retexture)."""
    if "_repacked" in pick:
        from mvc2_data import stagemerge
        rp, rt = pick["_repacked"]
        # stock_tex isn't needed by merge for sizing beyond len; pass the same
        # default TEX the slot ships with.
        with open(os.path.join(os.path.dirname(default_pol),
                               f"d_{slot}_tex.BIN"), "rb") as fh:
            stock_tex = fh.read()
        # STG08 (Abyss) needs the port at model index 60, not 0 - see stagemerge.
        di = stagemerge.draw_index_for(slot)
        if slot in fx_slots:
            from mvc2_data.stagemerge import stockfx
            key, name, _ = stockfx.SLOT_EFFECT[slot]
            try:
                fp = rp
                stockfx.room(slot, stock_pol, stock_tex, rp, rt)
                if key in stockfx.SEE_THROUGH:
                    fp = prepped_port(rp, rt, cache_dir or os.path.join(
                        os.path.dirname(os.path.dirname(default_pol)), "repack_cache"))
                    if fp is None:
                        raise stagemerge.MergeError("Steam prep failed")
                a, b = stagemerge.merge(stock_pol, stock_tex, slot, fp, rt,
                                        draw_index=di)
                pol, tex, name = stockfx.apply(slot, stock_pol, stock_tex,
                                               fp, rt, a, b)
                return pol, tex, f"+{name}"
            except Exception as e:
                note = f"{name} skipped: {e}"
            pol, tex = stagemerge.merge(stock_pol, stock_tex, slot, rp, rt,
                                        draw_index=di)
            return pol, tex, note
        pol, tex = stagemerge.merge(stock_pol, stock_tex, slot, rp, rt,
                                    draw_index=di)
        return pol, tex, ""
    tex_data = open(pick["tex"], "rb").read()
    pol_data = open(pick["pol"] or default_pol, "rb").read()
    if pick.get("port"):
        # a raw training port (used as-is, not merged): normalise its translucent
        # strip order too, so it renders right on Steam like the merged ports
        from mvc2_data import stagemerge
        pol_data = stagemerge.sort_translucent_strips(pol_data)
    return pol_data, tex_data, ""


def sync_arcade_ai(rom, enabled, log):
    """Install/remove the Arcade AI pack to match `enabled`. Returns (rom,
    record-to-save or None). Never fails the run: problems are logged."""
    try:
        from mvc2_data import arcade_ai
    except Exception as e:                      # pack missing from this build
        if enabled:
            print(f"Arcade: unavailable ({e})")
        return rom, None
    try:
        with open(ARCADE_AI_STATE, encoding="utf-8-sig") as fh:
            record = json.load(fh)
    except (OSError, ValueError):
        record = {}
    try:
        rom, record, msg = arcade_ai.sync(rom, enabled, record)
    except Exception as e:
        msg = f"Arcade: skipped ({e})"
        print(msg)
        log.append(msg)
        return rom, None
    if msg:
        print(msg)
        log.append(msg)
        log.append("")
    return rom, record


def load_stage_playlist(name):
    """Stage keys of the named playlist, or None (= no playlist: all kept
    stages roll). A missing or empty playlist is ignored with a warning."""
    if not name:
        return None
    try:
        with open(STAGE_PLAYLISTS, encoding="utf-8-sig") as f:
            keys = (json.load(f).get("playlists") or {}).get(name)
    except (OSError, ValueError, AttributeError):
        keys = None
    if not keys:
        print(f"Stages: playlist '{name}' is missing or empty - using all "
              "kept stages instead.")
        return None
    return list(keys)


def randomize_stages(rom, stages_dir, quiet, dry_run, only_selected=False,
                     distribute_ports=False, playlist=None, fx_slots=()):
    """Roll every slot's pool and rebuild the ROM. Returns (rom, log_lines).

    With distribute_ports, ported/custom stages (the training library) are also
    merged into the animated slots on the fly, so any port can appear anywhere.

    With a playlist (list of stage keys), unlocked slots draw ONLY from it:
    each slot takes a playlist stage that fits and hasn't been used yet; once
    those run out stages repeat; a slot no playlist stage fits gets its stock
    (default) stage. Rejected stages are skipped. Locks still win.
    """
    manifest = load_stage_manifest(stages_dir)
    if not manifest:
        print("Stages: no stage data downloaded yet - run Download/Update first.")
        return rom, []
    try:
        with open(VANILLA_STAGE_HASHES_FILE, "r") as f:
            vanilla = json.load(f)
    except Exception:
        vanilla = {}
    verdicts = load_stage_verdicts()
    state = load_stage_state()
    locks = load_stage_locks()
    pools = build_stage_pools(manifest, stages_dir)
    pl = set(playlist) if playlist else None
    pl_used = set()                 # playlist stages already placed this run

    # Every payload we could ever have installed counts as "ours".
    bins = os.path.join(stages_dir, "bins")
    known = set()
    if os.path.isdir(bins):
        for f in os.listdir(bins):
            if f.upper().endswith(".BIN"):
                known.add(_file_md5(os.path.join(bins, f)))

    entries = stagelib.parse_toc(rom)
    replacements = {}
    log = ["", "Stages:"]
    protected_kept, newly_protected = [], []
    slot_names = {e["id"]: e.get("n", e["id"]) for e in manifest.get("stages", [])}

    # Ported/custom stages (the training library), mergeable into any slot.
    ports = [v for v in pools.get(stagelib.TRAINING_SLOT, []) if v.get("port")]
    repack_cache = os.path.join(stages_dir, "repack_cache")
    eligible_ports = []          # [(port_variant, natural (repacked_pol, repacked_tex))]
    if distribute_ports:
        try:
            from mvc2_data import stagemerge      # stdlib import; numpy stays lazy
        except Exception as e:
            print(f"  Warning: cross-slot stage merge unavailable ({e})")
            distribute_ports = False
    if distribute_ports:
        # Repack every mergeable port at its NATURAL atlas count once (cached on
        # disk). Most slots allow 7-16 records and ports pack into 2-4, so this
        # is all a slot needs; tight slots (STG03/0C, 4 records) fold down below.
        builds = [p for p in ports if p.get("pol") and is_pipeline_port(p["pol"])
                  and not p.get("imported")]     # imports stay in their slot
        for p in builds:
            rp = repacked_port(p["pol"], p["tex"], repack_cache)
            eligible_ports.append((p, rp))     # rp None: may still fit some slots as is
        if not quiet:
            print(f"Cross-slot ports: {len(eligible_ports)} of {len(ports)} "
                  f"stages mergeable into animated slots")

    slot_order = list(stagelib.STAGE_SLOTS)
    if pl is not None:
        # Fill the tightest slots (smallest texture space) first and Training
        # last - Training takes any port, so it shouldn't use up a stage a
        # pickier slot needed. More distinct playlist stages, fewer repeats.
        def _cap(s):
            try:
                return os.path.getsize(os.path.join(bins, f"d_{s}_tex.BIN"))
            except OSError:
                return 1 << 30
        slot_order = sorted((s for s in slot_order
                             if s != stagelib.TRAINING_SLOT), key=_cap)
        slot_order.append(stagelib.TRAINING_SLOT)
    for slot in slot_order:
        default_pol = os.path.join(bins, f"d_{slot}_pol.BIN")
        default_tex = os.path.join(bins, f"d_{slot}_tex.BIN")
        if not (os.path.isfile(default_pol) and os.path.isfile(default_tex)):
            continue                    # can't guarantee geometry - skip slot
        stock_pol = open(default_pol, "rb").read()
        stock_tex = open(default_tex, "rb").read()
        # Safety: a variant without its own POL must match the slot's TEX
        # size, or it's mislabeled data that would corrupt the stage.
        want = len(stock_tex)
        safe = []
        for v in pools.get(slot, []):
            if v.get("port"):
                continue                # ports handled below (training uses raw)
            if v["pol"] is None and os.path.getsize(v["tex"]) != want:
                print(f"  Warning: {v['key']} TEX size doesn't fit slot "
                      f"{slot} - skipped (mislabeled?)")
                continue
            safe.append(v)
        if slot == stagelib.TRAINING_SLOT:
            # Training accepts a full custom stage as-is (no merge needed).
            safe += ports
        elif distribute_ports:
            # Animated slot: add each port that fits. Fit is a two-axis rule -
            # a port fits if it repacks into <= the slot's records AND <= its TEX
            # bytes. A port whose natural packing needs more atlases than the
            # slot has is folded down to the slot's record limit (more padding,
            # bigger TEX - hence the byte check). Merge happens at pick time.
            # Candidates = every gallery port (any-slot) + this slot's own pinned
            # drop-ins (STGxx_* pipeline ports the user placed for this slot).
            sr, sb = stagemerge.slot_caps(stock_pol, stock_tex)
            pinned = [(p, None) for p in pools.get(slot, []) if p.get("port")]
            for p, rp in eligible_ports + pinned:
                raw = port_as_is(p, stock_pol, stock_tex)
                if raw and not stagemerge.merge_ok(stock_pol, stock_tex, slot, *raw)[0]:
                    continue                 # e.g. no room for the DC stub in this slot
                if raw:                      # fits as is: no repack (keeps tiling)
                    pv = dict(p)
                    pv["_repacked"] = raw
                    safe.append(pv)
                    continue
                if rp is None:
                    rp = repacked_port(p["pol"], p["tex"], repack_cache)  # natural
                    if not rp:
                        continue
                rpol, rtex = rp
                if len(stagemerge.records(rpol)) > sr - 1:      # one record stays free (DC stub)
                    folded = repacked_port(p["pol"], p["tex"], repack_cache,
                                           max_tex=sr - 1)
                    if not folded:
                        continue            # can't fold to this slot's records
                    rpol, rtex = folded
                if stagemerge.fits(rpol, rtex, stock_pol, stock_tex) and                         stagemerge.merge_ok(stock_pol, stock_tex, slot, rpol, rtex)[0]:
                    pv = dict(p)
                    pv["_repacked"] = (rpol, rtex)
                    safe.append(pv)
        # kept + unreviewed roll by default; only-selected drops the unreviewed.
        # An empty pool falls through to "leave the slot as it is".
        if only_selected:
            pool = [v for v in safe if verdicts.get(v["key"]) == "keep"]
        else:
            pool = [v for v in safe if verdicts.get(v["key"]) != "delete"]
        # Playlist: unlocked slots draw only from it (fresh stages first, then
        # repeats), falling back to the slot's stock stage when none fits.
        pl_pool, pl_default = [], None
        if pl is not None:
            pl_pool = [v for v in safe if v["key"] in pl
                       and verdicts.get(v["key"]) != "delete"]
            pl_default = next((v for v in safe if v["key"] == f"d_{slot}"), None)
            fresh = [v for v in pl_pool if v["key"] not in pl_used]
            pool = fresh or pl_pool or ([pl_default] if pl_default else [])
        # A lock pins the slot to one variant (wins even over exclusion)
        locked = None
        lock_key = locks.get(slot)
        if lock_key:
            locked = next((v for v in safe if v["key"] == lock_key), None)
            if locked is None:
                # say WHY in last_run.txt too, so a user's log explains a lock
                # that didn't take (missing file vs. doesn't fit this slot)
                known_v = next((v for vs in pools.values() for v in vs
                                if v["key"] == lock_key), None)
                why = ("its stage files aren't downloaded - run Download / Update"
                       if known_v is None else
                       "it can't go in this slot (too big, or Training-only)")
                print(f"  Warning: locked stage {lock_key} unavailable for "
                      f"slot {slot} ({why}) - randomizing instead")
                log.append(f"  {slot} {slot_names.get(slot, slot)}: LOCK NOT "
                           f"APPLIED - {(known_v or {}).get('name', lock_key)}: "
                           f"{why}; picked randomly instead")
        if not pool and not locked:
            continue
        pol_i, tex_i = stagelib.slot_entries(slot)
        sname = slot_names.get(slot, slot)

        # A lock is an explicit "put this stage here" - it overrides protection
        # (both the sticky list and unknown-mod detection), so a slot the user
        # pinned always gets its locked stage, even over a mod the randomizer
        # didn't make. An unlocked slot keeps the normal protection behaviour.
        if locked:
            if slot in state["protected"]:
                state["protected"].remove(slot)   # lock supersedes stale protection
        else:
            if slot in state["protected"]:
                protected_kept.append(slot)
                log.append(f"  {slot} {sname}: (protected - existing mod kept)")
                continue
            cur_pol = stagelib.entry_hash(rom, pol_i, entries)
            cur_tex = stagelib.entry_hash(rom, tex_i, entries)
            ok = known | set(state["written"].get(slot, {}).values())
            v_h = vanilla.get(slot, {})
            ok |= {v_h.get("pol"), v_h.get("tex")}
            if cur_pol not in ok or cur_tex not in ok:
                state["protected"].append(slot)
                newly_protected.append(slot)
                log.append(f"  {slot} {sname}: (unknown mod detected - now protected)")
                continue

        # Pick, resolving the payload. A merged port can fail on an awkward
        # pairing; if so, drop it and re-roll from the rest of the pool (note:
        # never silently fall back to stock) - log the error either way.
        candidates = [locked] if locked else list(pool)
        # playlist fallbacks if every candidate fails: rest of the playlist,
        # then the stock stage
        tiers = ([pl_pool, [pl_default] if pl_default else []]
                 if pl is not None and not locked else [])
        tried = set()
        chosen = None
        while True:
            while not candidates and tiers:
                candidates = [c for c in tiers.pop(0) if c["key"] not in tried]
            if not candidates:
                break
            pick = locked or random.choice(candidates)
            try:
                pol_data, tex_data, fx_note = _resolve_stage_payload(
                    pick, slot, stock_pol, default_pol, fx_slots, repack_cache)
                chosen = pick
                break
            except Exception as e:
                print(f"  Warning: {pick['name']} could not be placed in slot "
                      f"{slot} ({e}) - rolling another")
                log.append(f"  {slot} {sname}: {pick['name']} FAILED ({e})")
                tried.add(pick["key"])
                candidates = [c for c in candidates if c is not pick]
                if locked:              # a locked pick that fails: give up the lock
                    locked = None
                    candidates = [c for c in pool if c["key"] not in tried]
                    if pl is not None:
                        tiers = [pl_pool, [pl_default] if pl_default else []]
        if chosen is None:
            log.append(f"  {slot} {sname}: (no usable stage - left as is)")
            continue
        merged = "_repacked" in chosen
        is_lock = bool(lock_key and chosen.get('key') == lock_key)
        if pl is not None:
            pl_used.add(chosen["key"])
        tag = (f"{chosen['name']} ({chosen['author']}) [{chosen['kind']}]"
               + (" [merged]" if merged else "")
               + (f" [{fx_note}]" if fx_note else "")
               + (" [locked]" if is_lock else "")
               + (" [playlist]" if pl is not None and not is_lock
                  and chosen["key"] in pl else "")
               + (" [default - no playlist stage fits]"
                  if pl is not None and not is_lock and chosen["key"] not in pl
                  else ""))
        log.append(f"  {slot} {sname}: {tag}")
        if not quiet:
            print(f"Stage {slot} {sname}: {tag}")
        if not dry_run:
            replacements[tex_i] = tex_data
            replacements[pol_i] = pol_data
            state["written"][slot] = {
                "pol": hashlib.md5(pol_data).hexdigest(),
                "tex": hashlib.md5(tex_data).hexdigest(),
            }

    if pl is not None:          # slots ran out of order: list them in slot order
        head, body = log[:2], log[2:]
        body.sort(key=lambda ln: (ln.strip()[:2], 0))   # stable: per-slot lines keep order
        log = head + body

    if newly_protected:
        print("NOTICE: Unrecognized stage mods detected for slot(s): "
              + ", ".join(newly_protected))
        print("  These slots are PROTECTED and won't be randomized.")
    if protected_kept and not quiet:
        print(f"Protected stage slots kept as-is: {', '.join(protected_kept)}")

    if not dry_run:
        if replacements:
            rom = stagelib.replace_entries(rom, replacements)
        save_stage_state(state)
    return rom, (log if len(log) > 2 else [])


# --------------------------------------------------------------------------
# Custom (drop-in) palette sheets
#
# custom/skins/<Character>/*.png joins that character's pool. Every sheet is
# validated against the gallery format first: indexed PNG, the character's
# exact canonical dimensions, and a byte-identical sprite index layout (only
# the palette may differ). This catches sheets dropped into the wrong
# character's folder, non-gallery sprite sheets, and index-scrambled exports
# that would render as confetti in-game.
# --------------------------------------------------------------------------

SHEET_SPECS_FILE = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "mvc2_data", "sheet_specs.json")
_sheet_specs = None


def load_sheet_specs():
    global _sheet_specs
    if _sheet_specs is None:
        try:
            with open(SHEET_SPECS_FILE, "r") as f:
                _sheet_specs = json.load(f)
        except Exception:
            _sheet_specs = {}
    return _sheet_specs


def validate_sheet(path, folder_name):
    """(ok, reason) - is this PNG a gallery-format sheet for this character?"""
    specs = load_sheet_specs()
    spec = specs.get(folder_name)
    if not spec:
        return True, ""              # no spec -> can't judge, allow
    try:
        with Image.open(path) as im:
            if im.mode != "P":
                return False, "not an indexed (P-mode) PNG"
            if im.size != (spec["w"], spec["h"]):
                other = [n for n, s in specs.items()
                         if (s["w"], s["h"]) == im.size]
                hint = (f" (size matches {other[0]})" if other
                        else " (not a gallery-format sheet)")
                return False, f"wrong sheet size for {folder_name}{hint}"
            digest = hashlib.md5(im.tobytes()).hexdigest()
        if digest != spec["md5"]:
            return False, ("sprite layout differs from the gallery standard "
                           "(colors would scramble in-game)")
    except Exception as e:
        return False, f"unreadable ({e})"
    return True, ""


def load_gallery_verdicts_raw():
    path = os.path.join(STATE_DIR, "palette_verdicts.json")
    try:
        if os.path.isfile(path):
            with open(path, "r") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def collect_sheets(skin_folder, folder_name, verdicts_raw, only_selected=False):
    """[(display_name, full_path)] for a character: gallery files plus valid
    custom drop-ins (shown as custom/<file>; verdict key <Char>/custom/<file>).

    Rejected palettes (verdict 'delete') are always excluded. With
    only_selected, unreviewed palettes are excluded too - just the kept ones
    ('keep') roll.
    """
    def wanted(key):
        v = verdicts_raw.get(key)
        if v == "delete":
            return False
        return v == "keep" if only_selected else True

    out = []
    if os.path.isdir(skin_folder):
        for f in sorted(os.listdir(skin_folder)):
            if f.lower().endswith(".png") and wanted(f"{folder_name}/{f}"):
                out.append((f, os.path.join(skin_folder, f)))
    cdir = os.path.join(CUSTOM_DIR, "skins", folder_name)
    if os.path.isdir(cdir):
        for f in sorted(os.listdir(cdir)):
            if not f.lower().endswith(".png"):
                continue
            if not wanted(f"{folder_name}/custom/{f}"):
                continue
            path = os.path.join(cdir, f)
            ok, why = validate_sheet(path, folder_name)
            if not ok:
                print(f"  Warning: custom palette {folder_name}/{f} "
                      f"skipped - {why}")
                continue
            out.append((f"custom/{f}", path))
    return out


def do_gallery_download(skins_dir):
    """Download the skins gallery from GitHub and merge into existing collection.

    Only adds new files — existing skins (including user's own custom palettes)
    are preserved.
    Safe to run repeatedly to pick up gallery updates.
    """
    print("=" * 60)
    print("MvC2 Skins Gallery Download")
    print("=" * 60)
    print(f"Source: {SKINS_REPO_ZIP}")
    print(f"Output: {skins_dir}")
    print()

    print("Downloading archive...")
    try:
        from mvc2_data import net
        response = net.urlopen(SKINS_REPO_ZIP)
        total = int(response.headers.get("Content-Length", 0))
        chunk_size = 256 * 1024  # 256 KB chunks
        chunks = []
        downloaded = 0
        while True:
            chunk = response.read(chunk_size)
            if not chunk:
                break
            chunks.append(chunk)
            downloaded += len(chunk)
            if total:
                pct = downloaded / total * 100
                bar_len = 40
                filled = int(bar_len * downloaded // total)
                bar = "#" * filled + "-" * (bar_len - filled)
                print(f"\r  [{bar}] {pct:5.1f}% — {downloaded / 1024 / 1024:.1f} / {total / 1024 / 1024:.1f} MB", end="", flush=True)
            else:
                print(f"\r  Downloaded {downloaded / 1024 / 1024:.1f} MB...", end="", flush=True)
        print()  # newline after progress bar
        zip_data = b"".join(chunks)
    except Exception as e:
        print(f"\nError downloading: {e}")
        return False

    print(f"Downloaded {len(zip_data) / 1024 / 1024:.1f} MB")
    print("Merging skins...")

    os.makedirs(skins_dir, exist_ok=True)
    added = 0
    existed = 0

    # Extract every palette in the archive. Rejected palettes are kept on disk
    # too (rejection is a view/pool choice, not a delete) so they can always be
    # reconsidered later - the whole archive is downloaded regardless, so there
    # is no bandwidth saving in skipping them. The managed skins/ tree mirrors
    # the repo (palettes removed upstream are pruned below); user drop-ins live
    # in custom/skins and are never touched.
    zip_skins = set()   # rel paths under skins/ present in the archive
    with zipfile.ZipFile(io.BytesIO(zip_data)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            if not info.filename.startswith(SKINS_ZIP_PREFIX):
                continue
            # Strip the prefix to get relative path within skins/
            rel_path = info.filename[len(SKINS_ZIP_PREFIX):]
            if not rel_path:
                continue
            zip_skins.add(rel_path.replace("\\", "/").lower())
            dest = os.path.join(skins_dir, rel_path)
            if os.path.isfile(dest):
                existed += 1
                continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as dst:
                dst.write(src.read())
            added += 1

    # Prune managed palettes that no longer exist upstream (skip if the archive
    # somehow had none, to avoid wiping everything on a bad download).
    removed = 0
    if zip_skins and os.path.isdir(skins_dir):
        for root, _dirs, files in os.walk(skins_dir):
            for fn in files:
                if not fn.lower().endswith(".png"):
                    continue
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, skins_dir).replace("\\", "/").lower()
                if rel not in zip_skins:
                    try:
                        os.remove(full)
                        removed += 1
                    except OSError:
                        pass
    print(f"Added {added} new skins ({existed} already existed"
          + (f", {removed} removed upstream" if removed else "") + ")")

    # Stage payloads + gallery media (added in 1.0.2). stages_dir layout:
    #   stages.json          manifest (always refreshed)
    #   bins/*.BIN           stage POL/TEX payloads
    #   previews/*.jpg       thumbnails + center/left/right stills
    stages_dir = DEFAULT_STAGES
    s_added = s_existed = 0
    zip_bins = set()       # basenames under stage-textures/ (.BIN)
    zip_previews = set()   # basenames under stages/ (.jpg)
    with zipfile.ZipFile(io.BytesIO(zip_data)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = os.path.basename(info.filename)
            if info.filename.startswith(STAGE_BINS_ZIP_PREFIX):
                if not name.upper().endswith(".BIN"):
                    continue
                zip_bins.add(name.lower())
                dest = os.path.join(stages_dir, "bins", name)
                # c_* payloads are content-hash-named (immutable); m_*/d_*
                # names are stable but their content can be updated upstream.
                refresh = name.startswith(("m_", "d_"))
            elif info.filename.startswith(STAGE_MEDIA_ZIP_PREFIX):
                if name == "stages.json":
                    dest = os.path.join(stages_dir, "stages.json")
                    refresh = True
                elif name.lower().endswith(".jpg"):
                    zip_previews.add(name.lower())
                    dest = os.path.join(stages_dir, "previews", name)
                    refresh = name.startswith(("m_", "d_"))
                else:
                    continue          # pan videos / other manifests
            elif info.filename.startswith(PRESETS_ZIP_PREFIX):
                if not name.lower().endswith(".json"):
                    continue
                dest = os.path.join(PRESETS_DIR, name)
                refresh = True        # curated mixes update over time
            else:
                continue
            if os.path.isfile(dest):
                if not refresh:
                    s_existed += 1
                    continue
                # refresh only when content actually changed (zip CRC check)
                crc = 0
                with open(dest, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        crc = zlib.crc32(chunk, crc)
                if crc == info.CRC:
                    s_existed += 1
                    continue
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with zf.open(info) as src, open(dest, "wb") as dst:
                dst.write(src.read())
            s_added += 1

    # Mirror the managed stage folders: prune bins/previews that are gone
    # upstream. A stage whose content changed re-appears under a new c_<hash>
    # name, so its old file is pruned here too. Guarded against empty sets.
    s_removed = 0

    def _prune(subdir, keep, exts):
        n = 0
        d = os.path.join(stages_dir, subdir)
        if not keep or not os.path.isdir(d):
            return 0
        for fn in os.listdir(d):
            if fn.lower().endswith(exts) and fn.lower() not in keep:
                try:
                    os.remove(os.path.join(d, fn))
                    n += 1
                except OSError:
                    pass
        return n

    s_removed += _prune("bins", zip_bins, (".bin",))
    s_removed += _prune("previews", zip_previews, (".jpg",))
    if s_added or s_existed or s_removed:
        print(f"Stages: {s_added} files added/refreshed "
              f"({s_existed} already present"
              + (f", {s_removed} removed upstream" if s_removed else "") + ")")
    _record_gallery_version(zip_data)
    return True


def _record_gallery_version(zip_data):
    """Remember which gallery commit this download was (GitHub writes the commit
    id into the archive's zip comment) so the app's update check can tell what's
    new since."""
    import datetime
    try:
        with zipfile.ZipFile(io.BytesIO(zip_data)) as zf:
            sha = zf.comment.decode("ascii", "ignore").strip()
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(os.path.join(STATE_DIR, "gallery_version.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"sha": sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None,
                       "downloaded": datetime.datetime.now(
                           datetime.timezone.utc).isoformat()}, f)
    except (OSError, zipfile.BadZipFile):
        pass


def build_parser():
    """Build the CLI argument parser."""
    p = argparse.ArgumentParser(
        description="Randomize MvC2 character palettes for Steam.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  %(prog)s --skins ./skins\n"
            "  %(prog)s --character Ryu --seed 42\n"
            "  %(prog)s --restore\n"
            "  %(prog)s --gallery-download --skins ./skins\n"
        ),
    )
    p.add_argument("--skins", help="Path to skins collection folder")
    p.add_argument("--game", help="Game install directory (auto-detected if omitted)")
    p.add_argument("--config", default=DEFAULT_CONFIG,
                   help="Path to config JSON (default: randomizer_config.json)")
    p.add_argument("--character", help="Only randomize a specific character")
    p.add_argument("--seed", type=int, help="Random seed for reproducible results")
    p.add_argument("--dry-run", action="store_true",
                   help="Show assignments without modifying files")
    p.add_argument("--reset-palettes", "--restore", dest="reset_palettes",
                   action="store_true",
                   help="Reset character palettes to vanilla (keeps other game data); "
                        "combine with --character to reset just one")
    p.add_argument("--unprotect", action="store_true",
                   help="Unlock protected characters (ones with external edits, e.g. "
                        "PalMod) so the randomizer may overwrite them; combine with "
                        "--character to unlock just one")
    p.add_argument("--stages", action="store_true",
                   help="Also randomize stages (or set randomize_stages in config)")
    p.add_argument("--fx", metavar="MODE", choices=FX_MODES,
                   help="Recolor effect palettes: " + " / ".join(FX_MODES)
                        + " (or set fx_mode in config)")
    p.add_argument("--quiet", action="store_true",
                   help="Suppress the per-character assignment list (still written to last_run.txt)")
    p.add_argument("--gallery-download", action="store_true",
                   help="Download/update skins from gallery (merges new, keeps existing)")
    p.add_argument("--list-characters", action="store_true",
                   help="List all valid character names")
    return p


def find_skin_file(skin_folder, filename):
    """Find a skin file by name, case-insensitive.

    Returns the actual filename on disk, or None if not found.
    """
    target = filename.lower()
    for f in os.listdir(skin_folder):
        if f.lower() == target:
            return f
    return None


def main():
    parser = build_parser()
    args = parser.parse_args()

    os.makedirs(STATE_DIR, exist_ok=True)   # loose state lives under data/

    # Load config (CLI args override config values)
    config = load_config(args.config)

    # Resolve skins path
    skins_dir = args.skins or config.get("skins_path") or DEFAULT_SKINS

    # Handle --list-characters (doesn't need game path)
    if args.list_characters:
        list_characters()
        return 0

    # Handle --gallery-download
    if args.gallery_download:
        if skins_dir == DEFAULT_SKINS and not args.skins and not config.get("skins_path"):
            print("Error: --gallery-download requires a skins path.")
            print("  Use --skins to specify where to download, e.g.:")
            print(f"    python {os.path.basename(__file__)} --gallery-download --skins C:/path/to/skins")
            print("  Or set skins_path in randomizer_config.json")
            return 1
        return 0 if do_gallery_download(skins_dir) else 1

    # Resolve game path
    game_path = args.game or config.get("game_path") or DEFAULT_STEAM_PATH

    # Find ARC file
    arc_path = find_arc(game_path)
    if not arc_path:
        print(f"Error: Could not find {ARC_FILENAME} in {game_path}")
        print("Use --game to specify the game install directory")
        return 1

    # Resolve --character filter (also scopes --reset-palettes / --unprotect)
    char_filter = args.character
    char_filter_id = None
    if char_filter:
        result = resolve_character(char_filter)
        if result[0] is None:
            print(f"Error: {result[1]}")
            return 1
        char_filter_id, resolved_name = result
        if resolved_name.lower() != char_filter.lower():
            print(f"Matched \"{char_filter}\" -> {resolved_name}")
        char_filter = resolved_name

    # Handle --restore
    if args.reset_palettes:
        return 0 if reset_palettes(arc_path, char_filter_id) else 1

    # Handle --unprotect
    if args.unprotect:
        return 0 if unprotect_palettes(arc_path, char_filter_id) else 1

    # Validate skins directory
    # (not needed when palettes aren't being randomized - e.g. Arcade-only use)
    if not os.path.isdir(skins_dir) and config.get("randomize_palettes", True):
        print(f"Error: Skins directory not found: {skins_dir}")
        print("Use --skins to specify the path, or --gallery-download to download them")
        return 1

    # Load skin locks (auto-generates skin_locks.txt if missing)
    locks = load_skin_locks(DEFAULT_LOCKS)

    # Set random seed
    seed = args.seed if args.seed is not None else config.get("seed")
    if seed is not None:
        random.seed(seed)
        print(f"Using seed: {seed}")

    print("=" * 60)
    print("MvC2 Randomizer")
    print("=" * 60)
    print(f"Game:  {arc_path}")
    print(f"Skins: {skins_dir}")
    if char_filter:
        print(f"Filter: {char_filter}")
    print()

    # Read ROM from the live arc so non-palette mods (stages etc.) are preserved.
    # Palette bytes are overwritten at absolute offsets, so prior randomization
    # doesn't affect the result.
    if not args.dry_run:
        print("Reading game archive...")
        rom = read_arc(arc_path)
        validate_rom(rom)
    else:
        rom = None

    # Arcade CPU-AI pack: install or remove it to match the setting, BEFORE the
    # palette work (it re-lays out the archive; the palette/FX entries don't move).
    ai_record = None
    run_log_pre = []
    if rom is not None:
        rom, ai_record = sync_arcade_ai(
            rom, bool(config.get("arcade_enabled", True) and config.get("arcade_ai", True)),
            run_log_pre)

    total_assigned = 0
    total_locked = 0
    run_log = list(run_log_pre)  # collected for last_run.txt

    verdicts_raw = load_gallery_verdicts_raw()   # palette keep/delete verdicts
    # False -> only kept palettes roll; True (default) -> kept + unreviewed roll
    only_selected = not config.get("include_unreviewed", True)

    # Vanilla palette data, used when a character has fewer palettes than
    # buttons: their block is reset to stock first so leftover slots show the
    # default colors instead of accumulating past runs' assignments.
    try:
        vanilla = load_vanilla_palettes()
    except Exception:
        vanilla = None

    # External-edit protection (PalMod etc.): a character whose current block
    # matches neither vanilla nor what we last wrote was edited by something
    # else - leave it completely alone and tell the user.
    state = load_palette_state()
    van_hash = vanilla_hashes(vanilla) if vanilla else {}
    legacy_hash = legacy_vanilla_hashes()
    protected_kept = []     # previously-protected characters skipped this run
    newly_protected = []    # external edits detected on this run

    # Randomization scope (Setup): each part can be switched off, and an off
    # part is left exactly as it is in the game file - not reset, not touched.
    do_palettes = config.get("randomize_palettes", True)
    do_fx = config.get("randomize_fx", True)
    if not do_palettes:
        print("Palettes: not randomized (turned off in Randomization scope).")
        run_log.append("Palettes: not randomized (turned off) - left as they were.")
        run_log.append("")

    for cid in (sorted(PLAYABLE_CHARS, key=lambda c: CHARACTERS[c])
                if do_palettes else []):
        char_name = CHARACTERS[cid]
        sname = safe_name(char_name)
        folder_name = CHAR_ID_TO_FOLDER.get(cid, sname)

        # Apply character filter
        if char_filter_id is not None and cid != char_filter_id:
            continue

        # A character at true stock was never "edited elsewhere" - lift a
        # protection that older versions set because their bundled vanilla
        # data wasn't actually stock.
        if (folder_name in state["protected"] and rom is not None
                and cid in van_hash and block_hash(rom, cid) == van_hash[cid]):
            state["protected"].remove(folder_name)
            if folder_name in state["notified"]:
                state["notified"].remove(folder_name)
        # Skip characters with protected (externally edited) palettes
        if folder_name in state["protected"]:
            protected_kept.append(folder_name)
            run_log.append(char_name)
            run_log.append("  (protected - existing edits kept)")
            run_log.append("")
            continue
        if rom is not None and cid in van_hash:
            cur = block_hash(rom, cid)
            if (cur != van_hash[cid] and cur != legacy_hash.get(cid)
                    and cur != state["written"].get(folder_name)):
                state["protected"].append(folder_name)
                newly_protected.append(folder_name)
                run_log.append(char_name)
                run_log.append("  (existing edits detected - now protected, kept as-is)")
                run_log.append("")
                continue

        # Collect sheets (kept + unreviewed, or kept-only; custom drop-ins too)
        skin_folder = os.path.join(skins_dir, folder_name)
        sheets = collect_sheets(skin_folder, folder_name, verdicts_raw,
                                only_selected)

        # Fewer palettes than buttons (possibly none): reset this character to
        # vanilla first, then fill what we can.
        if len(sheets) < len(BUTTON_NAMES):
            if not args.dry_run and vanilla and cid in vanilla:
                start = STEAM_PALETTE_OFFSETS[cid]
                block = vanilla[cid]
                rom[start:start + len(block)] = block
                state["written"].pop(folder_name, None)   # vanilla = clean slate
            if not sheets:
                run_log.append(char_name)
                run_log.append("  (no palettes - reset to vanilla)")
                run_log.append("")
                continue

        # Check which buttons are locked vs randomizable. Sheets are
        # (display_name, path) pairs; locks may reference custom/<file>.
        locked_buttons = {}   # btn_idx → (display, path)
        random_buttons = []   # btn_idx values to randomize
        for btn_idx, btn_name in enumerate(BUTTON_NAMES):
            lock_val = locks.get((folder_name, btn_name))
            if lock_val is not None:
                entry = None
                if lock_val.lower().startswith("custom/"):
                    cdir = os.path.join(CUSTOM_DIR, "skins", folder_name)
                    actual = (find_skin_file(cdir, lock_val[7:])
                              if os.path.isdir(cdir) else None)
                    if actual:
                        entry = (f"custom/{actual}", os.path.join(cdir, actual))
                else:
                    actual = find_skin_file(skin_folder, lock_val)
                    if actual:
                        entry = (actual, os.path.join(skin_folder, actual))
                if entry:
                    locked_buttons[btn_idx] = entry
                else:
                    # Locked file not found — warn and randomize instead
                    print(f"  Warning: locked skin not found: {lock_val}")
                    print(f"    ({folder_name}/{lock_val} — will randomize instead)")
                    random_buttons.append(btn_idx)
            else:
                random_buttons.append(btn_idx)

        # Assign random skins to unlocked buttons. Files already used by locks
        # are excluded so a locked palette can't also land on a random slot.
        # With a short pool, shuffle which buttons get skins so the vanilla
        # slots vary run to run.
        locked_files = {d.lower() for d, _p in locked_buttons.values()}
        pool = [s for s in sheets if s[0].lower() not in locked_files]
        if len(pool) < len(random_buttons):
            random.shuffle(random_buttons)
        random_assignments = assign_skins(pool, len(random_buttons)) if random_buttons else []

        btn_log = []
        any_applied = False

        for btn_idx, btn_name in enumerate(BUTTON_NAMES):
            if btn_idx in locked_buttons:
                skin_file, skin_path = locked_buttons[btn_idx]
                if args.dry_run:
                    btn_log.append(f"  {btn_name}: {skin_file} [locked]")
                else:
                    if apply_skin(rom, cid, btn_idx, skin_path):
                        btn_log.append(f"  {btn_name}: {skin_file} [locked]")
                        any_applied = True
                    else:
                        btn_log.append(f"  {btn_name}: [failed] {skin_file}")
                total_locked += 1
            elif random_buttons and btn_idx in random_buttons:
                idx = random_buttons.index(btn_idx)
                if idx < len(random_assignments):
                    skin_file, skin_path = random_assignments[idx]
                    if args.dry_run:
                        btn_log.append(f"  {btn_name}: {skin_file}")
                    else:
                        if apply_skin(rom, cid, btn_idx, skin_path):
                            btn_log.append(f"  {btn_name}: {skin_file}")
                            any_applied = True
                        else:
                            btn_log.append(f"  {btn_name}: [failed] {skin_file}")
                else:
                    # Short pool — this button keeps its vanilla palette.
                    btn_log.append(f"  {btn_name}: (vanilla)")

        if btn_log:
            if not args.quiet:
                print(f"{char_name}")
            run_log.append(char_name)
            for line in btn_log:
                if not args.quiet:
                    print(line)
                run_log.append(line)
            run_log.append("")
            total_assigned += 1

            # Body-derived extras (animation frames, rockets...) follow the new skins.
            if any_applied and not args.dry_run:
                apply_body_extras(rom, cid)
            # Effect colours imported from a game file win over the derived ones.
            if not args.dry_run:
                apply_custom_fx(rom, cid)

            # Remember what we wrote so later external edits can be detected.
            if not args.dry_run:
                state["written"][folder_name] = block_hash(rom, cid)

    print()

    if newly_protected:
        print("NOTICE: Existing palette edits (PalMod or similar) detected for:")
        print("  " + ", ".join(newly_protected))
        print("  These characters are now PROTECTED - the randomizer will leave")
        print("  them alone. To include them again, reset them to vanilla or")
        print("  unlock them (app: Randomize tab / CLI: --unprotect).")
        print()
    if protected_kept:
        print(f"Protected characters kept as-is: {', '.join(protected_kept)}")
        print()

    # Effect-palette recolor (opt-in via --fx or config fx_mode). Runs after
    # skins so FX wins on any sheet it owns; sources colors from vanilla so the
    # result is independent of which skin landed this run. Every run first
    # reverts the entries the PREVIOUS run recolored (fx_applied.json) back to
    # vanilla, so turning FX down/off never strands last run's colors.
    fx_mode = args.fx or config.get("fx_mode", "Default")
    if not do_fx and not args.fx:
        print("FX: not touched (turned off in Randomization scope).")
        run_log.append("FX: not touched (turned off) - effect colors left as they were.")
    if rom is not None and not args.dry_run and (do_fx or args.fx):
        skip_fx = set()
        for folder in state["protected"]:
            cid2 = FOLDER_TO_CHAR_ID.get(folder)
            if cid2 is not None:
                skip_fx.add(cid2)

        # 1) Revert whatever the last FX run wrote.
        touched = set()
        try:
            with open(FX_APPLIED, encoding="utf-8-sig") as fh:
                prev = json.load(fh)
        except (OSError, ValueError):
            prev = {}
        if prev:
            restore_entries(rom, prev, skip_uids=skip_fx, only_uid=char_filter_id)
            for k in prev:
                touched.add(int(k))

        # 2) Apply the current mode and any per-palette locks; record what wrote.
        fx_targets = load_fx_targets()
        applied = {}
        changed = 0
        # Per-palette locks ({sheet_id: {mode, base?, seed?}}) win over the global.
        try:
            with open(FX_LOCKS, encoding="utf-8-sig") as fh:
                fx_locks = json.load(fh)
                if not isinstance(fx_locks, dict):
                    fx_locks = {}
        except (OSError, ValueError):
            fx_locks = {}
        if (fx_mode and fx_mode != "Default") or fx_locks:
            # Per-sheet on/off overrides from the GUI FX tab; absent id -> default_on.
            fx_enabled = None
            try:
                with open(FX_STATE, encoding="utf-8-sig") as fh:
                    overrides = json.load(fh)
                if isinstance(overrides, dict) and overrides:
                    fx_enabled = set()
                    for d in fx_targets.values():
                        for s in d["sheets"]:
                            if overrides.get(s["id"], s["default_on"]):
                                fx_enabled.add(s["id"])
            except (OSError, ValueError):
                fx_enabled = None
            fx_log = []
            changed = apply_fx(rom, fx_mode, targets=fx_targets, enabled=fx_enabled,
                               chaos_seed=int(config.get("fx_chaos_seed", 0) or 0),
                               only_uid=char_filter_id, skip_uids=skip_fx,
                               locks=fx_locks,
                               applied_out=applied, log=fx_log,
                               base_color=config.get("fx_global_color") or None,
                               gradient=config.get("fx_gradient") or "Normal",
                               neon=config.get("fx_neon_color") or "Auto")
            for k in applied:
                touched.add(int(k))
            # Imported effect colours win over any mode or lock.
            for cid2 in STEAM_PALETTE_OFFSETS:
                if cid2 not in skip_fx and (char_filter_id is None or cid2 == char_filter_id)                         and apply_custom_fx(rom, cid2):
                    touched.add(cid2)
            if changed:
                print(f"FX: recolored {changed} effect sheet(s)"
                      f" [{fx_mode}{', +locks' if fx_locks else ''}]")
                run_log.append("")
                run_log.append(f"FX effects [{fx_mode}]:")
                run_log.extend(fx_log)
                run_log.append("")

        # 3) Persist the new applied-record (for next run's revert).
        try:
            with open(FX_APPLIED, "w", encoding="utf-8") as fh:
                json.dump({str(k): v for k, v in applied.items()}, fh)
        except OSError:
            pass

        # 4) Re-baseline the write-hash of every character FX touched (reverted
        #    or recolored), so our own edits aren't later flagged as external.
        for cid2 in touched:
            if cid2 in skip_fx or cid2 not in CHARACTERS:
                continue
            folder = CHAR_ID_TO_FOLDER.get(cid2, safe_name(CHARACTERS[cid2]))
            state["written"][folder] = block_hash(rom, cid2)
    elif fx_mode and fx_mode != "Default" and args.dry_run:
        print("[dry-run] FX recolor skipped (needs the ROM); run without --dry-run.")

    # Stage randomization (opt-in via --stages or config randomize_stages)
    if (args.stages or config.get("randomize_stages", True)) and rom is not None:
        rom, stage_log = randomize_stages(rom, DEFAULT_STAGES,
                                          args.quiet, args.dry_run,
                                          only_selected,
                                          config.get("distribute_ports", True),
                                          load_stage_playlist(
                                              config.get("stage_playlist")),
                                          stage_effect_slots(config))
        run_log.extend(stage_log)
        # Quiet mode (the app) prints no per-slot lines: give a summary, and
        # always surface locks that didn't take or stages that failed.
        picks = [ln for ln in stage_log if ln[:4].strip()[:2] in stagelib.STAGE_SLOTS
                 and ": " in ln and "LOCK NOT APPLIED" not in ln
                 and " FAILED (" not in ln]
        problems = [ln.strip() for ln in stage_log
                    if "LOCK NOT APPLIED" in ln or " FAILED (" in ln]
        if args.quiet and picks:
            n_lock = sum("[locked]" in ln for ln in picks)
            print(f"Stages: {len(picks)} slot(s) set ({n_lock} locked, "
                  f"{len(picks) - n_lock} rolled) - full list in last_run.txt")
        for ln in problems:
            print(f"  Stage {ln}")
    elif args.stages and rom is None:
        print("[dry-run] Stage roll skipped (needs the ROM); run without --dry-run.")

    if args.dry_run:
        print(f"[dry-run] Would randomize {total_assigned} characters"
              f" ({total_locked} slots locked)")
        print("No files were modified.")
    else:
        print("Writing modified archive...")
        write_arc(arc_path, rom)
        save_palette_state(state)
        if ai_record is not None:
            try:
                with open(ARCADE_AI_STATE, "w") as fh:
                    json.dump(ai_record, fh)
            except OSError:
                pass
        # Save assignment log so user can check what was applied
        with open(LAST_RUN_LOG, "w") as f:
            f.write("\n".join(run_log) + "\n")
        print(f"Done! Randomized {total_assigned} characters"
              f" ({total_locked} slots locked)")
        print(f"Assignments saved to: {LAST_RUN_LOG}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
