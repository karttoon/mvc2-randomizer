"""Keep a slot's own animated stock models over a merged port (snow, bats, rats, vulture).

merge() hides every stock model; keep() runs on its result and puts the wanted
ones back, byte for byte, with their textures in the first unused records after
the port's (the last record stays merge()'s empty stub). The slot's game code
moves them by itself, so an effect only ever plays in its own slot(s).

From Port Factory's stock_keep/keep_models.py (Stage Extraction, 2026-12-28).
Steam-tested: snow 0F, bats 05, rats 02, vulture 01. 0E / 0A run the same code
with the same model numbers. stdlib only.

Snow (see-through) also needs the port prepared so Steam paints it before the
snow - behind.py, when present; without it snow is not offered.
"""
import struct

from .merge_slot import (MergeError, records, model_spans, mesh_texids, header,
                         POL_RAM, TEX_RAM, REC)

STUB = 128 * 128 * 2
NONE = 0xFFFFFFFF

# effect key -> (display name, {slot: stock model numbers})
EFFECTS = {
    "snow":    ("Snow",    {"0F": (23, 24)}),
    "bats":    ("Bats",    {"05": (18, 19, 20), "0E": (18, 19, 20)}),
    "rats":    ("Rats",    {"02": (35, 36, 37, 38)}),
    "vulture": ("Vulture", {"01": (14, 15), "0A": (14, 15)}),
}
SEE_THROUGH = {"snow"}          # needs behind.py's port prep on Steam

SLOT_EFFECT = {s: (k, name, models) for k, (name, slots) in EFFECTS.items()
               for s, models in slots.items()}


def snow_supported():
    try:
        from . import behind  # noqa: F401
        return True
    except Exception:
        return False


def slot_effect(slot):
    """(key, name, models) for a slot that has an effect, else None. The snow
    slot reports None while the Steam prep module is missing."""
    e = SLOT_EFFECT.get(slot.upper())
    if e and e[0] in SEE_THROUGH and not snow_supported():
        return None
    return e


def _tid(b, o):
    return struct.unpack_from("<I", b, o)[0]


def _needed(models, stock_pol):
    sp = model_spans(stock_pol)
    ids = {k: mesh_texids(stock_pol, *sp[k]) or [] for k in models}
    need = sorted({_tid(stock_pol, o) for k in models for o in ids[k]} - {NONE})
    return sp, ids, need


def room(slot, stock_pol, stock_tex, port_pol, port_tex):
    """Cheap check that keep() can fit this slot's effect over the port:
    raises MergeError when it can't (texture records or TEX room). Run it
    before the slow snow prep."""
    e = SLOT_EFFECT.get(slot.upper())
    if not e:
        raise MergeError(f"slot {slot} has no stage effect")
    srecs, n = records(stock_pol), len(records(port_pol))
    _, _, need = _needed(e[2], stock_pol)
    if n + len(need) > len(srecs) - 1:
        raise MergeError(f"{len(need)} texture record(s) needed, port uses {n} of {len(srecs)}")
    at = ((len(port_tex) + 31) & ~31) + STUB
    for r in need:
        s = srecs[r]
        at += s["w"] * s["h"] * 2
        if at > len(stock_tex):
            raise MergeError(f"no TEX room for stock texture {r} ({at:,} of {len(stock_tex):,})")
        at = (at + 31) & ~31


def keep(models, stock_pol, stock_tex, port_pol, port_tex, out_pol, out_tex):
    """out_pol/out_tex = merge() of stock + this port. Returns the pair with the
    given stock models visible again. Raises MergeError if there is no room."""
    srecs, n = records(stock_pol), len(records(port_pol))
    sp, ids, need = _needed(models, stock_pol)   # sizes from the STOCK pol: a merged
    if n + len(need) > len(srecs) - 1:            # the last record stays the empty stub
        raise MergeError(f"{len(need)} texture record(s) needed, port uses {n} of {len(srecs)}")
    pol, tex = bytearray(out_pol), bytearray(out_tex)
    trs = header(stock_pol)[2] - POL_RAM
    at, new = ((len(port_tex) + 31) & ~31) + STUB, {}   # behind the port's art and the stub
    for i, r in enumerate(need):
        s = srecs[r]; size = s["w"] * s["h"] * 2; a0 = s["base"] - TEX_RAM; new[r] = n + i
        if at + size > len(out_tex):
            raise MergeError(f"no TEX room for stock texture {r} ({at + size:,} of {len(out_tex):,})")
        if any(tex[at:at + size]) or a0 + size > len(stock_tex):
            raise MergeError(f"TEX space for stock texture {r} is not free")
        tex[at:at + size] = stock_tex[a0:a0 + size]
        struct.pack_into("<HHBBHII", pol, trs + (n + i) * REC,
                         s["w"], s["h"], s["fmt"], s["fl"], 0, TEX_RAM + at, 0)
        at = (at + size + 31) & ~31
    ptr = header(out_pol)[0] - POL_RAM          # table isn't in file order; only starts from it
    for k in models:
        s, e = sp[k]; dst = _tid(pol, ptr + 4 * k) - POL_RAM
        if mesh_texids(out_pol, dst, dst + e - s) != [o - s + dst for o in ids[k]]:
            raise MergeError(f"stock model {k} was replaced by the port")
        pol[dst:dst + e - s] = stock_pol[s:e]
        for o in ids[k]:
            if _tid(stock_pol, o) != NONE:
                struct.pack_into("<I", pol, o - s + dst, new[_tid(stock_pol, o)])
    return bytes(pol), bytes(tex)


def apply(slot, stock_pol, stock_tex, port_pol, port_tex, out_pol, out_tex):
    """Keep this slot's effect over a merged port. Returns (pol, tex, name).
    Raises MergeError when the port leaves no room (caller places it plain)."""
    e = SLOT_EFFECT.get(slot.upper())
    if not e:
        raise MergeError(f"slot {slot} has no stage effect")
    key, name, models = e
    pol, tex = keep(models, stock_pol, stock_tex, port_pol, port_tex, out_pol, out_tex)
    if key in SEE_THROUGH:
        from . import behind
        pol = behind.push_back(pol)[0]
    return pol, tex, name
