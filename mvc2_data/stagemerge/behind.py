"""Paint a whole port BEHIND a stock see-through effect (slot 0F's snowfall) on the Steam Collection.

Why: Steam draws stage models in two lists. Solid meshes come first, with depth test and depth write. See-through
meshes come second: depth test, NO depth write, whole meshes sorted far to near by the distance of the centre in the
mesh header, ties in file order, strips in file order. The stock snow sits at distance 1700..5400 and port meshes
have centre 0,0,0, so a port hides the snow twice: its solid walls through depth, its see-through art by being
painted later. (A Dreamcast sorts see-through pixels by real depth; nothing here changes its picture beyond that.)

  prep_port(port_pol, port_tex) -> port_pol    before merge(). Solid strips that stand up move to the see-through
        list, and all see-through strips get one back-to-front order that holds from every camera the game uses.
        Floor strips stay solid, so flakes still land behind them. The texture is only read. Run it LAST, on exactly
        the bytes handed to merge() (the raw port if it fits as is, else the repacked / folded one). A port with
        nothing to move comes back unchanged. Slow step (seconds): cache it by content hash.
  push_back(merged_pol) -> (pol, n)            after merge(). Sends the mesh centres of the port far back, so all of
        it is painted before the effect. n = meshes changed. Instant.

Both raise MergeError when the result would not be safe. numpy only, one process, deterministic: no random numbers,
no clock, no set / hash order in any decision.

How the order is found: every camera view is drawn once into a list of pixels that knows which triangle is behind
which. That gives "a before b" counts per pair of triangles; everything after that is bookkeeping on those counts.
Strips that block each other in a circle are split in halves, single triangles are cut by the plane of the one they
cross, and splits the final order does not need are joined again.
"""
import math
import struct

import numpy as np

from . import tex as TEX
from .merge_slot import (MHDR, PORT_MARK, POL_RAM, TEX_RAM, TOTAL, XHDR, BAKED, MergeError, header, model_spans,
                         records)

VERSION = 1            # put it in the cache key: a new version may order a port differently
W, H = 320, 240        # half the game's picture: a quarter of the work, checked against full size
EYES = [(x, y, 812.4) for y in (95, 260, 500, 900) for x in range(-960, 961, 160)]     # the game's camera range
FOCAL = (H / 2) / math.tan(math.radians(43) / 2)
NEAR = 5.0
TH = 2                 # pixels (of 76,800): a conflict no bigger than this in every view is ignored
BUD = 10               # pixels a knot of strips may keep wrong instead of being cut
ROUNDS = 40
CUT = .05              # units a triangle must reach through another one's plane to be cut by it
MAX_MODEL = 104_960    # bytes the port model may have: slot 0F's largest stock model
FAR = -60000.0         # z of the port's mesh centres after push_back
FLOOR_Y = 62           # a strip that lies flat and is not higher than this is floor
MARK_RADIUS = struct.unpack("<f", PORT_MARK)[0]


class _Strip:
    __slots__ = ("hd", "f", "v", "t")

    def __init__(self, hd, f, v, t):
        self.hd, self.f, self.v, self.t = hd, f, v, t          # t = triangle numbers, in strip order

    def z(self):                                               # the same sum merge()'s strip sort uses
        zs = self.v[:, 2].tolist()
        return sum(zs) / len(zs)


# ---------------------------------------------------------------- reading
def _parse(p):
    """(start of the meshes, end of the meshes, [(80-byte header, [(flag, vertices)])]) of a one-model port."""
    if header(p)[1] != 1:
        raise MergeError("not a raw port (more than one model)")
    s, e = model_spans(p)[0]
    k, ms = s + MHDR, []
    while k + XHDR <= e:
        pcw, = struct.unpack_from("<I", p, k)
        tot, = struct.unpack_from("<I", p, k + TOTAL)
        if pcw >> 28 not in (8, 9) or not tot or k + XHDR + tot > e:
            break
        q, stop, st = k + XHDR, k + XHDR + tot, []
        while q < stop:
            f, c = struct.unpack_from("<II", p, q) if q + 8 <= stop else (0, 0)
            if not 3 <= c <= 4096 or q + 8 + c * 32 > stop:
                raise MergeError("port has a strip this step can't read")
            st.append((f, np.frombuffer(p, "<f4", c * 8, q + 8).reshape(c, 8).copy()))
            q += 8 + c * 32
        ms.append((bytes(p[k:k + XHDR]), st))
        k = stop
    if not ms:
        raise MergeError("port has no meshes")
    return s + MHDR, k, ms


def _is_floor(v):
    q = v[:, :3].astype(float)
    n = np.cross(q[1:-1] - q[:-2], q[2:] - q[:-2])
    return q[:, 1].max() <= FLOOR_Y and np.abs(n[:, 1]).sum() > .69 * max(np.linalg.norm(n, axis=1).sum(), 1e-9)


def _alphas(p, t):
    out = []
    for r in records(p):
        o, w, h = r["base"] - TEX_RAM, r["w"], r["h"]
        if o < 0 or o + w * h * 2 > len(t):
            raise MergeError("port texture record reaches past its TEX")
        out.append(None if r["fmt"] == 1 else np.asarray(TEX.decode(t[o:o + w * h * 2], w, h, r["fmt"]))[..., 3])
    return out


# ---------------------------------------------------------------- one camera view
def _clip(tri, eye):
    """Camera-space triangles (x, y, distance, u, v); those that cross the near plane are cut there."""
    q = tri[:, :, [0, 1, 2, 6, 7]].astype(float)
    q[:, :, 0] -= eye[0]
    q[:, :, 1] -= eye[1]
    q[:, :, 2] = eye[2] - q[:, :, 2]
    ok = q[:, :, 2] >= NEAR
    full, part = ok.all(1), ok.any(1) & ~ok.all(1)
    ids, out = [np.nonzero(full)[0]], [q[full]]
    for i in np.nonzero(part)[0]:
        o = []
        for a, b in zip(q[i], np.roll(q[i], -1, 0)):
            if a[2] >= NEAR:
                o.append(a)
            if (a[2] >= NEAR) != (b[2] >= NEAR):
                o.append(a + (b - a) * ((NEAR - a[2]) / (b[2] - a[2])))
        for j in range(1, len(o) - 1):
            ids.append(np.array([i]))
            out.append(np.array([[o[0], o[j], o[j + 1]]]))
    return np.concatenate(ids), np.concatenate(out)


def _draw(tri, eye, uv):
    """Every pixel centre each triangle covers: (triangle, pixel, 1/distance, u, v)."""
    ids, q = _clip(tri, eye)
    d = 1 / q[:, :, 2]
    x, y = W / 2 + FOCAL * q[:, :, 0] * d, H / 2 - FOCAL * q[:, :, 1] * d
    den = (x[:, 1] - x[:, 0]) * (y[:, 2] - y[:, 0]) - (x[:, 2] - x[:, 0]) * (y[:, 1] - y[:, 0])
    y0 = np.clip(np.ceil(y.min(1) - .5), 0, H).astype(int)
    y1 = np.clip(np.floor(y.max(1) - .5) + 1, 0, H).astype(int)
    k = (np.abs(den) > 1e-6) & (y1 > y0) & (x.max(1) > 0) & (x.min(1) < W)
    ids, q, d, x, y, den, y0, y1 = (a[k] for a in (ids, q, d, x, y, den, y0, y1))
    n = y1 - y0
    row = np.repeat(np.arange(len(ids)), n)                    # one entry per triangle and picture row
    yy = np.arange(len(row)) - np.repeat(np.cumsum(n) - n, n) + y0[row] + .5
    lo, hi = np.full(len(row), -np.inf), np.full(len(row), np.inf)
    for i in range(3):                                         # the three edges bound the row from left and right
        j = (i + 1) % 3
        s = np.sign(den)
        a, b = -(y[:, j] - y[:, i]) * s, (x[:, j] - x[:, i]) * s
        c = -(a * x[:, i] + b * y[:, i])
        r = -(b[row] * yy + c[row])
        ar = a[row]
        with np.errstate(divide="ignore", invalid="ignore"):
            e = r / ar
        lo = np.where(ar > 0, np.maximum(lo, e), lo)
        hi = np.where(ar < 0, np.minimum(hi, e), hi)
        lo = np.where((ar == 0) & (r > 0), np.inf, lo)
    x0 = np.ceil(np.clip(lo, 0, W + 1) - .5).astype(int).clip(0, W)
    x1 = (np.floor(np.clip(hi, -1, W) - .5).astype(int) + 1).clip(0, W)
    m = np.maximum(x1 - x0, 0)
    r = np.repeat(np.arange(len(row)), m)
    xi = np.arange(len(r)) - np.repeat(np.cumsum(m) - m, m) + x0[r]
    t = row[r]
    X, Y = xi + .5, yy[r]
    l1 = ((X - x[t, 0]) * (y[t, 2] - y[t, 0]) - (x[t, 2] - x[t, 0]) * (Y - y[t, 0])) / den[t]
    l2 = ((x[t, 1] - x[t, 0]) * (Y - y[t, 0]) - (X - x[t, 0]) * (y[t, 1] - y[t, 0])) / den[t]
    l0 = 1 - l1 - l2
    mixv = lambda a: l0 * a[t, 0] + l1 * a[t, 1] + l2 * a[t, 2]
    iz = mixv(d)
    pix = (yy[r] - .5).astype(int) * W + xi
    if not uv:
        return ids[t], pix, iz, None, None
    return ids[t], pix, iz, mixv(q[:, :, 3] * d) / iz, mixv(q[:, :, 4] * d) / iz


class _View:
    """One camera: the see-through pixels that lie over each other, and from them how often triangle a lies behind b."""

    def __init__(self, eye, solid, tri, tid, alphas):
        self.eye = eye
        zb = np.zeros(W * H)
        if len(solid):
            _, pix, iz, _, _ = _draw(solid, eye, False)
            np.maximum.at(zb, pix, iz)
        t, pix, iz, u, v = _draw(tri, eye, True)
        k = iz >= zb[pix] * .99999                             # behind solid ground: not seen
        t, pix, iz, u, v = t[k], pix[k], iz[k], u[k], v[k]
        full = np.ones(len(t), bool)
        keep = np.ones(len(t), bool)
        tt = tid[t]
        for i, a in enumerate(alphas):
            if a is None:
                continue
            m = np.nonzero(tt == i)[0]
            h, w = a.shape
            al = a[np.floor(((1 - v[m]) % 1) * h).astype(int) % h, np.floor((u[m] % 1) * w).astype(int) % w]
            keep[m], full[m] = al > 8, al >= 250
        cnt = np.bincount(pix[keep], minlength=W * H)
        keep &= cnt[pix] > 1                                   # alone on its pixel: nothing to order
        t, pix, iz, full = t[keep], pix[keep], iz[keep], full[keep]
        o = np.lexsort((-iz, pix))
        self.t, self.pix, self.iz, self.full = t[o].astype(np.int32), pix[o].astype(np.int32), iz[o], full[o]
        self.pairs = self._count(slice(None))

    def _count(self, sel):
        """[(a, b, pixels)]: a lies behind b and can be seen through what is before it, or b is right in front."""
        t, pix, iz, full = self.t[sel], self.pix[sel], self.iz[sel], self.full[sel]
        n = len(t)
        if n < 2:
            return np.zeros((3, 0), np.int64)
        first = np.r_[True, pix[1:] != pix[:-1]]
        start = np.maximum.accumulate(np.where(first, np.arange(n), 0))
        cs = np.r_[0, np.cumsum(full)]
        front = np.nonzero(cs[:n] == cs[start])[0]             # nothing opaque before it
        out = []
        for d in range(1, 14):
            front = front[front + d < n]
            front = front[pix[front] == pix[front + d]]
            if not len(front):
                break
            k = front[iz[front] > iz[front + d] * 1.00002]
            out.append(t[k + d].astype(np.int64) << 32 | t[k])
        if not out:
            return np.zeros((3, 0), np.int64)
        c, m = np.unique(np.concatenate(out), return_counts=True)
        return np.stack([c >> 32, c & 0xFFFFFFFF, m])

    def recut(self, old, planes, new):
        """Triangle `old` was cut into the triangles `new`: planes[0] = (normal, offset, side with one piece), planes[1]
        halves the other side = (normal, offset, piece behind it, piece before it)."""
        m = np.nonzero(self.t == old)[0]
        self.pairs = self.pairs[:, (self.pairs[0] != old) & (self.pairs[1] != old)]
        if not len(m):
            return
        d = 1 / self.iz[m]
        px = self.pix[m]
        X = np.stack([(px % W + .5 - W / 2) * d / FOCAL + self.eye[0],
                      (H / 2 - px // W - .5) * d / FOCAL + self.eye[1], self.eye[2] - d], 1)
        a = [X @ q[0] - q[1] for q in planes]
        lab = np.full(len(m), new[planes[0][2]])
        q = a[0] >= 0 if planes[0][2] == 0 else a[0] < 0       # the side that has more than one piece
        lab[q] = np.where(a[1][q] < 0, new[planes[1][2]], new[planes[1][3]]) if len(planes) > 1 else new[1 - planes[0][2]]
        self.t[m] = lab
        hit = np.zeros(W * H, bool)
        hit[px] = True
        p = self._count(hit[self.pix])
        k = np.isin(p[0], new) | np.isin(p[1], new)
        self.pairs = np.concatenate([self.pairs, p[:, k]], 1)


# ---------------------------------------------------------------- strips and knots
def _conflicts(views, items, ntri):
    """M[a, b] = pixels (worst view) that need strip a painted before strip b; own[a] = strip a is wrong in itself."""
    n = len(items)
    lab, pos = np.zeros(ntri, np.int64), np.zeros(ntri, np.int64)
    for i, s in enumerate(items):
        lab[s.t], pos[s.t] = i, np.arange(len(s.t))
    M = np.zeros(n * n)
    for w in views:
        a, b, c = w.pairs
        la, lb = lab[a], lab[b]
        k = (la != lb) | (pos[a] > pos[b])
        np.maximum(M, np.bincount(la[k] * n + lb[k], weights=c[k], minlength=n * n), out=M)
    M = M.reshape(n, n)
    own = M.diagonal().copy()
    np.fill_diagonal(M, 0)
    return M, own


def _knots(A):
    """Groups of strips that block each other in a circle."""
    r = A | np.eye(len(A), dtype=bool)
    while True:
        f = r.astype(np.float32)
        q = f @ f > 0
        if (q == r).all():
            break
        r = q
    m, seen, out = r & r.T, set(), []
    for i in range(len(A)):
        if i not in seen:
            g = np.nonzero(m[i])[0].tolist()
            seen.update(g)
            if len(g) > 1:
                out.append(g)
    return out


def _back(M, g):
    """The edges to give up so the knot can be ordered (greedy): [(pixels, i, j)] = i should come before j but won't."""
    S = M[np.ix_(g, g)]
    S = S * (S > TH)
    left, head, tail = list(range(len(g))), [], []
    while left:
        X = S[np.ix_(left, left)]
        o, i_ = X.sum(1), X.sum(0)
        k = int(np.argmin(o))
        if o[k] <= 0:
            tail.append(left.pop(k))
            continue
        k = int(np.argmin(i_))
        if i_[k] <= 0:
            head.append(left.pop(k))
            continue
        head.append(left.pop(int(np.argmax(o - i_))))
    pos = {x: k for k, x in enumerate(head + tail[::-1])}
    return [(float(S[a, b]), g[a], g[b]) for a, b in zip(*np.nonzero(S)) if pos[a] > pos[b]]


def _halves(s):
    c = len(s.t) // 2
    return [_Strip(s.hd, s.f, s.v[:c + 2].copy(), s.t[:c]), _Strip(s.hd, s.f, s.v[c:].copy(), s.t[c:])]


def _mix(p, q, t):
    """The vertex at t between p and q. Baked-light vertices hold packed colours in words 4-5: mixed per channel."""
    m = np.zeros(8, "<f4")
    baked = p[3:4].view("<u4")[0] == 0x7F00
    k = [0, 1, 2, 6, 7] if baked else slice(None)
    m[k] = p[k] + (q[k] - p[k]) * t
    if baked:
        a, b, c = p.view(np.uint8), q.view(np.uint8), m.view(np.uint8)
        c[12:16] = a[12:16]
        c[16:24] = np.rint(a[16:24] + (b[16:24].astype(float) - a[16:24]) * t).astype(np.uint8)
    return m


def _cut(s, o, views, count):
    """Single triangle s cut by the plane of triangle o -> its pieces (new triangle numbers from count), or None."""
    n = np.cross(o.v[1, :3].astype(float) - o.v[0, :3], o.v[2, :3].astype(float) - o.v[0, :3])
    l = np.linalg.norm(n)
    if l < 1e-6:
        return None
    n = n / l
    c = float(n @ o.v[0, :3])
    d = s.v[:, :3].astype(float) @ n - c
    if d.min() > -CUT or d.max() < CUT:
        return None
    P = [[], []]
    for i in range(3):
        j = (i + 1) % 3
        P[int(d[i] >= 0)].append(s.v[i])
        if (d[i] >= 0) != (d[j] >= 0):
            m = _mix(s.v[i], s.v[j], d[i] / (d[i] - d[j]))
            P[0].append(m)
            P[1].append(m)
    one = 0 if len(P[0]) == 3 else 1                           # the side that is a single triangle
    tris, planes = [None, None], [(n, c, one)]
    tris[one] = np.array(P[one], "<f4")
    q = P[1 - one]
    if len(q) == 3:
        tris[1 - one] = np.array(q, "<f4")
    else:                                                      # four corners: two triangles along the diagonal q0-q2
        tris[1 - one] = np.array([q[0], q[1], q[2]], "<f4")
        tris.append(np.array([q[2], q[3], q[0]], "<f4"))
        a, b, e = (x[:3].astype(float) for x in (q[0], q[2], q[1]))
        f = np.cross(b - a, np.cross(b - a, e - a))
        k = float(f @ a)
        planes.append((f, k, 1 - one, 2) if f @ e < k else (f, k, 2, 1 - one))
    new = list(range(count, count + len(tris)))
    for w in views:
        w.recut(int(s.t[0]), planes, new)
    return [_Strip(s.hd, s.f, v, np.array([k])) for v, k in zip(tris, new)]


_TURNS = [[0, 1, 2], [1, 2, 0], [2, 0, 1], [2, 1, 0], [1, 0, 2], [0, 2, 1]]


def _joined(a, b):
    """a then b as one strip when they share an edge, else None. Single triangles may be turned (nothing is culled)."""
    for x in ([a.v[p] for p in _TURNS] if len(a.v) == 3 else [a.v]):
        e = x[-2:].tobytes()
        for y in ([b.v[p] for p in _TURNS] if len(b.v) == 3 else [b.v]):
            if y[:2].tobytes() == e:
                return np.vstack([x, y[2:]])
    return None


def _contract(items, A):
    """Undo splits: join two pieces that share an edge unless something must be painted between them."""
    items, A, n = list(items), A.copy(), len(items)
    pts = [{x.tobytes() for x in s.v} for s in items]
    alive = [True] * n

    def between(i, j):
        seen = np.zeros(n, bool)
        todo = A[i].copy()
        todo[j] = False
        while todo.any():
            seen |= todo
            if A[todo, j].any():
                return True
            todo = A[todo].any(0) & ~seen
            todo[i] = False
        return False

    again = True
    while again:
        again, by = False, {}
        for i in range(n):
            if alive[i]:
                by.setdefault(items[i].hd, []).append(i)
        for g in by.values():
            for i in g:
                for j in g:
                    if i == j or not alive[i] or not alive[j] or A[j, i] or pts[i].isdisjoint(pts[j]):
                        continue
                    w = _joined(items[i], items[j])
                    if w is None or len(w) > 64 or between(i, j) or between(j, i):
                        continue
                    items[i] = _Strip(items[i].hd, items[i].f, w, np.r_[items[i].t, items[j].t])
                    pts[i] = {x.tobytes() for x in w}
                    A[i] |= A[j]
                    A[:, i] |= A[:, j]
                    A[i, i] = False
                    A[j] = False
                    A[:, j] = False
                    alive[j], again = False, True
    k = [i for i in range(n) if alive[i]]
    return [items[i] for i in k], A[np.ix_(k, k)]


def _runs(items, A):
    """The order as few meshes as possible; inside a mesh z goes up, so merge()'s strip sort changes nothing."""
    need, zs = A.sum(0).astype(int), [s.z() for s in items]
    left, heads, runs = list(range(len(items))), list(dict.fromkeys(s.hd for s in items)), []

    def run(h):
        nd, r = need.copy(), []
        cand = sorted((i for i in left if items[i].hd == h), key=lambda i: (zs[i], i))
        z, again = -math.inf, True
        while again:
            again = False
            for i in cand:
                if zs[i] >= z and nd[i] <= 0:
                    r.append(i)
                    z = zs[i]
                    nd -= A[i]
                    cand.remove(i)
                    again = True
                    break
        return r

    while left:
        best = max((run(h) for h in heads), key=len)
        if not best:
            best = [min(left, key=lambda i: (need[i], i))]      # a knot worth less than BUD
        for i in best:
            left.remove(i)
            need -= A[i]
        runs.append([items[i] for i in best])
    return runs


def _mesh(hd, st):
    out = []
    for i, (f, v) in enumerate(st):
        v = v.astype("<f4")                                    # a copy
        v.view("<u4")[:, [0, 7]] |= 1                          # NaomiLib knows a vertex by bit 0 of x and of v
        out.append(struct.pack("<II", f & ~0x80 | (0x80 if i else 0), len(v)) + v.tobytes())
    b = b"".join(out)
    return hd[:TOTAL] + struct.pack("<I", len(b)) + b


def _order(items, views, ntri, limit):
    """Cut knots until the strips can be put in order -> (strips, A[a, b] = a before b), or None: over the size limit."""
    for rnd in range(ROUNDS):
        M, own = _conflicts(views, items, ntri)
        bad = _knots(M > TH)
        rep = {i: _halves(items[i]) for i in np.nonzero(own > max(TH, BUD / 4))[0].tolist() if len(items[i].t) > 1}
        dead = 0
        if rnd == ROUNDS - 1:
            break
        for g in bad:
            if any(i in rep for i in g):
                continue
            B = _back(M, g)
            if sum(b[0] for b in B) <= BUD:                    # a few wrong pixels in the worst view: not worth a cut
                for _, i, j in B:
                    M[i, j] = 0
                dead += 1
                continue
            done = False
            for w, i, j in sorted(B, reverse=True):
                if w <= TH:
                    break
                if i in rep or j in rep:
                    done = True
                    continue
                ni, nj = len(items[i].t), len(items[j].t)
                if max(ni, nj) > 1:
                    both = min(ni, nj) > 1 and max(ni, nj) < 2 * min(ni, nj)
                    for k in ([i, j] if both else [i if ni >= nj else j]):
                        rep[k] = _halves(items[k])
                    done = True
                    continue
                for x, y in ((i, j), (j, i)):
                    c = _cut(items[x], items[y], views, ntri)
                    if c:
                        rep[x], done = c, True
                        ntri += len(c)
                        break
            if done:
                continue
            k = max(g, key=lambda i: len(items[i].t))          # that pair can't be cut: halve the longest strip
            if len(items[k].t) > 1:
                rep[k] = _halves(items[k])
                continue
            for i in g:                                        # else cut any crossing pair
                for j in g:
                    if i != j and i not in rep and j not in rep and max(M[i, j], M[j, i]) > TH:
                        c = _cut(items[i], items[j], views, ntri)
                        if c:
                            rep[i] = c
                            ntri += len(c)
        if not rep:
            break
        items = [y for i, s in enumerate(items) for y in rep.get(i, [s])]
        if sum(8 + 32 * len(s.v) for s in items) > 2 * limit:
            return None

    for g in _knots(M > TH):                                   # what no cut can solve: give up the fewest pixels
        for _, i, j in _back(M, g):
            M[i, j] = 0
    return _contract(items, M > TH)


# ---------------------------------------------------------------- the two steps
def prep_port(port_pol, port_tex, max_model=MAX_MODEL):
    p, t = bytes(port_pol), bytes(port_tex)
    a, e, ms = _parse(p)
    solid, sheer, moved = [], [], 0
    for hd, st in ms:
        if hd[3] & 7:
            sheer.append((hd, st))
            continue
        flat = [_is_floor(v) for _, v in st]
        moved += flat.count(False)
        if any(flat):
            solid.append((hd, [s for s, k in zip(st, flat) if k]))
        if not all(flat):
            sheer.append((hd[:3] + bytes([hd[3] & ~7 | 2]) + hd[4:], [s for s, k in zip(st, flat) if not k]))
    if not moved:
        return p

    alphas = _alphas(p, t)
    items, last, tris, tids = [], [], [], []
    for hd, st in sheer:
        tid, = struct.unpack_from("<i", hd, 0x20)
        if tid >= len(alphas):
            raise MergeError("port mesh uses a texture record it doesn't have")
        opaque = tid < 0 or struct.unpack_from("<I", hd, 8)[0] >> 19 & 1 or alphas[tid] is None
        if not opaque and not (alphas[tid] > 8).any():
            last.append((hd, sorted(st, key=lambda s: sum(s[1][:, 2].tolist()) / len(s[1]))))   # invisible floor: stays last
            continue
        h2 = hd[:3] + bytes([hd[3] & ~7 | 2]) + hd[4:TOTAL]
        for f, v in st:
            n = len(v) - 2
            items.append(_Strip(h2, f, v, np.arange(len(tris), len(tris) + n)))
            tris += [v[i:i + 3] for i in range(n)]
            tids += [-1 if opaque else tid] * n
    ground = [v[i:i + 3] for _, st in solid for _, v in st for i in range(len(v) - 2)]
    ground = np.array(ground).reshape(-1, 3, 8)
    T, tids, ntri = np.array(tris), np.array(tids), len(tris)
    views = [_View(eye, ground, T, tids, alphas) for eye in EYES]

    got = _order(items, views, ntri, max_model)
    out = b""
    if got:
        body = b"".join(_mesh(hd, st) for hd, st in solid)
        body += b"".join(_mesh(r[0].hd, [(s.f, s.v) for s in r]) for r in _runs(*got))
        body += b"".join(_mesh(hd, st) for hd, st in last)
        out = p[:a] + body + p[e:]
        _parse(out)
    if not got or len(out) - (a - MHDR) > max_model:
        raise MergeError("port gets too big for the slot when its walls are put in order")
    return out


def push_back(merged_pol):
    b = bytearray(merged_pol)
    mt, mc = header(b)[:2]
    ptrs = [struct.unpack_from("<I", b, mt - POL_RAM + 4 * i)[0] - POL_RAM for i in range(mc)]
    e = min([x for x in ptrs if x > ptrs[0]] + [len(b)])       # merge() may have moved models: the table isn't in file order
    k, n, seen = ptrs[0] + MHDR, 0, 0
    while k + XHDR <= e:
        pcw, = struct.unpack_from("<I", b, k)
        tot, = struct.unpack_from("<I", b, k + TOTAL)
        if pcw >> 28 not in (8, 9) or not tot or k + XHDR + tot > e:
            break
        seen += b[k + 0x1C:k + 0x20] == PORT_MARK
        if pcw >> 24 & 7:
            if struct.unpack_from("<f", b, k + 0x1C)[0] < 2 * -FAR:       # must still reach the camera, or a Dreamcast culls it
                b[k + 0x1C:k + 0x20] = PORT_MARK
            struct.pack_into("<3f", b, k + 0x10, 0, 0, FAR)
            n += 1
        k += XHDR + tot
    if not seen:
        raise MergeError("model 0 is not a port")
    return bytes(b), n
