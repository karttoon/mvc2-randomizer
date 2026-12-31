"""Carnival (STG03 / STG0C) merge for ports too big for one stock model: the port is cut in two, the POL keeps its stock size.

  merge_split(stock_pol, stock_tex, slot, port_pol, port_tex, sort=True) -> (pol, tex)      (same contract as merge_slot.merge)

Model 0 (the still backdrop, unit matrix) draws the first half. Model 30 draws the second: the stage code (set03_07_set) places it once at
(-150, 850, -900), turned 25 degrees about y, and never writes to it, moves it or hides it again. Its vertices go through the inverse of that
placement, so both halves land where the port has them. The two halves lie in the spans of stock models 0 and 9 (the two big ones). Model 9
itself can NOT draw port art: the stage code turns it every frame; its table entry gets model 30's (hidden) stock bytes instead.

What moves to model 30: the LAST solid strips and / or the FIRST see-through strips of the port.
 - solid: model 30 is submitted after model 0, so a suffix keeps the submission order (matters for coplanar pieces only)
 - see-through: Steam sorts meshes far to near by the depth of their header centre AFTER placement, over all models in one queue, ties in
   submission order. The moved meshes get a centre at world (0, 0, -60000), the ones that stay keep 0,0,0: the prefix is painted first."""
import math, struct
try:
    from . import merge_slot as M
except ImportError:
    from mvc2_data.stagemerge import merge_slot as M

SECOND, WHEEL = 30, 9                    # table index that draws the second half / the other big span's owner
POS = (-150.0, 850.0, -900.0)
ANG = int(25 * 65536 / 360 + 0.5) * 2 * math.pi / 65536
FAR = (0.0, 0.0, -60000.0)
SLOTS = {"03": 194008, "0C": 192208}     # stock POL sizes this was made for


def to_local(x, y, z, move=True):
    """World -> model 30: the inverse of translate(POS) * rotateY(ANG)."""
    if move:
        x, y, z = x - POS[0], y - POS[1], z - POS[2]
    c, s = math.cos(ANG), math.sin(ANG)
    return x * c - z * s, y, x * s + z * c


def to_world(x, y, z):
    c, s = math.cos(ANG), math.sin(ANG)
    return x * c + z * s + POS[0], y + POS[1], -x * s + z * c + POS[2]


def parse(pol):
    """(model header, [(mesh header, [strip bytes])], tail) of the port's only model."""
    if M.header(pol)[1] != 1:
        raise M.MergeError("port has more than one model")
    s, e = M.model_spans(pol)[0]
    meshes, k = [], s + M.MHDR
    while k + M.XHDR <= e:
        tot = struct.unpack_from("<I", pol, k + M.TOTAL)[0]
        if struct.unpack_from("<I", pol, k)[0] >> 28 not in (8, 9) or not tot or k + M.XHDR + tot > e:
            break
        strips, q = [], k + M.XHDR
        while q < k + M.XHDR + tot:
            n = 8 + 32 * struct.unpack_from("<I", pol, q + 4)[0]
            if n == 8 or q + n > k + M.XHDR + tot:
                raise M.MergeError("port strip runs past its mesh")
            strips.append(bytes(pol[q:q + n]))
            q += n
        meshes.append((bytes(pol[k:k + M.XHDR]), strips))
        k += M.XHDR + tot
    return bytes(pol[s:s + M.MHDR]), meshes, bytes(pol[k:e])


def pack(head, meshes, tail):
    b = bytearray(head)
    for hd, strips in meshes:
        body = b"".join(struct.pack("<I", struct.unpack_from("<I", s)[0] & ~0x80 | (0x80 if i else 0)) + s[4:]
                        for i, s in enumerate(strips))
        b += hd[:M.TOTAL] + struct.pack("<I", len(body)) + body
    return bytes(b) + tail


def cut(meshes, solid, clear):
    """Move the last `solid` solid strips and the first `clear` see-through strips -> (stay, go)."""
    total = sum(len(s) for h, s in meshes if h[3] & 7 == 0)
    stay, go, a, b = [], [], 0, 0
    for hd, strips in meshes:
        if hd[3] & 7:
            k = min(max(clear - b, 0), len(strips)); b += len(strips)
            parts = (strips[k:], strips[:k])
        else:
            k = min(max(total - solid - a, 0), len(strips)); a += len(strips)
            parts = (strips[:k], strips[k:])
        for p, out in zip(parts, (stay, go)):
            if p:
                out.append((hd, p))
    return stay, go


def size(meshes, tail):
    return M.MHDR + len(tail) + sum(M.XHDR + sum(map(len, s)) for _, s in meshes)


def points(strips):
    return {s[o:o + 12] for s in strips for o in range(8, len(s), 32)}


def choose(meshes, tail, big, small):
    """The cut that fits with the fewest vertices shared between the halves (a shared edge is computed through two matrices), then the
    fewest bytes moved. Returns (stay, go, stay_is_big)."""
    solid = [s for h, ss in meshes if h[3] & 7 == 0 for s in ss][::-1]
    clear = [s for h, ss in meshes if h[3] & 7 for s in ss]
    every = {}
    for s in solid + clear:
        for p in points([s]):
            every[p] = every.get(p, 0) + 1
    full, best = size(meshes, tail), None
    # shared vertices for (a, b) by counting each point's uses inside the moved part
    for a in range(len(solid) + 1):
        base = {}
        for s in solid[:a]:
            for p in points([s]):
                base[p] = base.get(p, 0) + 1
        shared = sum(1 for p, n in base.items() if n < every[p])
        moved = sum(map(len, solid[:a]))
        for b in range(len(clear) + 1):
            if b:
                moved += len(clear[b - 1])
                for p in points([clear[b - 1]]):
                    n = base.get(p, 0)
                    base[p] = n + 1
                    shared += (n + 1 < every[p]) - (0 < n < every[p])
            if full - moved > big + 2 * M.XHDR or not a + b:
                continue
            if moved > big or (best and (shared, moved) >= best[0]):
                continue
            stay, go = cut(meshes, a, b)
            x, y = size(stay, tail), size(go, tail)
            if stay and go and ((x <= big and y <= small) or (x <= small and y <= big)):
                best = ((shared, moved), stay, go, not x <= small)
    if best is None:
        raise M.MergeError("port does not fit in two halves")
    return best[1], best[2], best[3], best[0]


def place(meshes):
    """Meshes for model 30: vertices (and normals, unless the fields hold baked light) into its space, both marker bits set."""
    out = []
    for hd, strips in meshes:
        baked = struct.unpack_from("<i", hd, 0x24)[0] == M.BAKED
        h = bytearray(hd)
        struct.pack_into("<3f", h, 0x10, *to_local(*(FAR if hd[3] & 7 else (0.0, 0.0, 0.0))))
        new = []
        for s in strips:
            b = bytearray(s)
            for o in range(8, len(b), 32):
                struct.pack_into("<3f", b, o, *to_local(*struct.unpack_from("<3f", b, o)))
                b[o] |= 1
                if not baked:
                    struct.pack_into("<3f", b, o + 12, *to_local(*struct.unpack_from("<3f", b, o + 12), move=False))
            new.append(bytes(b))
        out.append((bytes(h), new))
    return out


def decal(blob):
    """merge_slot's decal switch (it only sees the first half)."""
    b, j = bytearray(blob), M.MHDR
    while j + M.XHDR <= len(b) and struct.unpack_from("<I", b, j)[0] >> 28 in (8, 9):
        if struct.unpack_from("<i", b, j + M.TEXID)[0] >= 0 and struct.unpack_from("<i", b, j + 0x24)[0] != M.BAKED:
            struct.pack_into("<I", b, j + M.TSP, struct.unpack_from("<I", b, j + M.TSP)[0] & ~(3 << M.SHADE))
        j += M.XHDR + struct.unpack_from("<I", b, j + M.TOTAL)[0]
    return bytes(b)


def as_port(pol, blob):
    """A one-model port POL holding `blob`, with the port's texture records."""
    mt, mc, trs, tre = M.header(pol)
    s = M.model_spans(pol)[0][0]
    if not (trs - M.POL_RAM < s and tre - M.POL_RAM <= s):
        raise M.MergeError("port texture records lie after its model")
    return bytes(pol[:s]) + blob


def merge_split(stock_pol, stock_tex, slot, port_pol, port_tex, sort=True):
    spans, full = M.usable_spans(stock_pol), M.model_spans(stock_pol)
    if len(stock_pol) != SLOTS.get(slot) or len(spans) != 37:
        raise M.MergeError(f"slot {slot} is not a stock Carnival file")
    # strips are sorted in world space, before the cut: model 30's own space is turned
    port = M.sort_translucent_strips(port_pol) if sort else bytes(port_pol)
    head, meshes, tail = parse(port)
    s0, s9 = spans[0][1] - spans[0][0], spans[WHEEL][1] - spans[WHEEL][0]
    if size(meshes, tail) <= max(s0, s9):
        return M.merge(stock_pol, stock_tex, slot, port, port_tex, sort=False)
    stay, go, _, _ = choose(meshes, tail, max(s0, s9), min(s0, s9))
    a, b = pack(head, stay, tail), decal(pack(head, place(go), tail))
    # merge() puts half A in model 0's own span if it fits, else in model 9's (and swaps the entries): entry 9 then names the free span
    out, tex = M.merge(stock_pol, stock_tex, slot, as_port(port, a), port_tex, sort=False)
    out = bytearray(out)
    table = M.header(out)[0] - M.POL_RAM
    ptr = list(struct.unpack_from("<37I", out, table))
    at = ptr[WHEEL] - M.POL_RAM
    room = {spans[0][0]: s0, spans[WHEEL][0]: s9}[at]
    if len(b) > room:                    # B doesn't fit the span that's left: refuse rather than grow the file
        raise M.MergeError("halves landed in the wrong spans")
    out[at:at + room] = b + b"\0" * (room - len(b))
    ptr[WHEEL], ptr[SECOND] = ptr[SECOND], ptr[WHEEL]
    struct.pack_into("<37I", out, table, *ptr)
    end = spans[-1][1]
    assert len(out) == len(stock_pol), "POL size changed"
    assert out[end:] == stock_pol[end:full[-1][1]], "game data after model 36 changed"
    assert out[spans[1][0]:spans[1][0] + 4] == stock_pol[spans[1][0]:spans[1][0] + 4] and ptr[1] == M.POL_RAM + spans[1][0], "model 1 moved"
    return bytes(out), tex
