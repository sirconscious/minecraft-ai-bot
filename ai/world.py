"""World model: a 3D grid of block codes, built from a scan of the Minecraft world
(or generated synthetically for offline simulations).

Each cell holds one character:
    '0'  passable (air, grass, flowers...)  -> the bot can stand inside it
    '1'  solid and diggable (dirt, stone, logs...) -> the bot can stand ON it, or dig it
    '2'  solid, do not dig (bedrock, fences, sand/gravel...) -> obstacle
    '3'  liquid (water, lava) -> never enter, never dig next to it
Cells outside the scanned box are treated as '2' (unknown = obstacle).
"""
import math
import random

PASSABLE, SOLID, HARD, LIQUID = "0", "1", "2", "3"


class GridWorld:
    def __init__(self, origin, size, data):
        self.ox, self.oy, self.oz = origin          # world coords of cell (0,0,0)
        self.sx, self.sy, self.sz = size            # box dimensions
        self.data = bytearray(data, "ascii") if isinstance(data, str) else data
        assert len(self.data) == self.sx * self.sy * self.sz

    # index layout must match bot/helpers.js scan(): x fastest, then z, then y
    def _idx(self, x, y, z):
        x -= self.ox; y -= self.oy; z -= self.oz
        if 0 <= x < self.sx and 0 <= y < self.sy and 0 <= z < self.sz:
            return (y * self.sz + z) * self.sx + x
        return -1

    def cell(self, x, y, z):
        i = self._idx(x, y, z)
        return HARD if i < 0 else chr(self.data[i])

    def set(self, x, y, z, code):
        i = self._idx(x, y, z)
        if i >= 0:
            self.data[i] = ord(code)

    def passable(self, x, y, z):
        return self.cell(x, y, z) == PASSABLE

    def solid(self, x, y, z):
        return self.cell(x, y, z) in (SOLID, HARD)

    def standable(self, x, y, z):
        """Feet and head cells free, floor below is solid."""
        return self.passable(x, y, z) and self.passable(x, y + 1, z) and self.solid(x, y - 1, z)

    def contains(self, x, y, z):
        return self._idx(x, y, z) >= 0

    def nearest_standable_in_column(self, x, y, z, span=6):
        for d in range(span + 1):
            for yy in (y - d, y + d):
                if self.standable(x, yy, z):
                    return (x, yy, z)
        return None

    def top_down(self):
        """For the dashboard: per (x,z) the height of the highest solid block and its type.
        Returns rows of strings: 'w' water, else a digit 0-9 for relative height."""
        rows = []
        for z in range(self.sz):
            row = []
            for x in range(self.sx):
                ch = "."
                for y in range(self.sy - 1, -1, -1):
                    c = chr(self.data[(y * self.sz + z) * self.sx + x])
                    if c == LIQUID:
                        ch = "w"; break
                    if c in (SOLID, HARD):
                        ch = str(min(9, y * 10 // max(1, self.sy))); break
                row.append(ch)
            rows.append("".join(row))
        return rows


# ---------------------------------------------------------------------------
# Synthetic terrain for offline experiments (no Minecraft needed)
# ---------------------------------------------------------------------------
def generate_terrain(size=64, height=24, seed=0, trees=40, ponds=2):
    """Rolling hills + trees + ponds. Returns (GridWorld, list_of_log_positions)."""
    rnd = random.Random(seed)
    sx = sz = size
    sy = height
    data = bytearray(b"0" * (sx * sy * sz))
    w = GridWorld((0, 0, 0), (sx, sy, sz), data)
    p = [rnd.uniform(0, 6.28) for _ in range(4)]
    heights = {}
    for x in range(sx):
        for z in range(sz):
            h = 8 + 2.5 * math.sin(x / 7 + p[0]) + 2.5 * math.cos(z / 9 + p[1]) \
                + 1.5 * math.sin((x + z) / 5 + p[2]) + 1.0 * math.cos((x - z) / 4 + p[3])
            h = int(round(h))
            heights[(x, z)] = h
            for y in range(0, h + 1):
                w.set(x, y, z, HARD if y == 0 else SOLID)
    # ponds: replace a few low surface cells with water
    for _ in range(ponds):
        cx, cz, r = rnd.randrange(8, sx - 8), rnd.randrange(8, sz - 8), rnd.randint(3, 5)
        level = heights[(cx, cz)]
        for x in range(cx - r, cx + r + 1):
            for z in range(cz - r, cz + r + 1):
                if 0 <= x < sx and 0 <= z < sz and (x - cx) ** 2 + (z - cz) ** 2 <= r * r:
                    w.set(x, heights[(x, z)], z, LIQUID)
    logs = []
    for _ in range(trees):
        x, z = rnd.randrange(2, sx - 2), rnd.randrange(2, sz - 2)
        y0 = heights[(x, z)] + 1
        if w.cell(x, y0 - 1, z) != SOLID or y0 + 6 >= sy:
            continue
        trunk = rnd.randint(4, 6)
        for y in range(y0, y0 + trunk):
            w.set(x, y, z, SOLID)
            logs.append((x, y, z))
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for y in (y0 + trunk - 1, y0 + trunk):
                    if (dx or dz) and w.cell(x + dx, y, z + dz) == PASSABLE:
                        w.set(x + dx, y, z + dz, SOLID)      # leaves
    return w, logs


def random_standable(world, rnd, tries=5000):
    for _ in range(tries):
        x = rnd.randrange(world.ox, world.ox + world.sx)
        z = rnd.randrange(world.oz, world.oz + world.sz)
        for y in range(world.oy + world.sy - 2, world.oy, -1):
            if world.standable(x, y, z):
                return (x, y, z)
    return None
