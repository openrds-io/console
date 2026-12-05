"""QR codes as SVG, for setting up an authenticator app (the otpauth:// link). Byte mode, error correction level M,
the smallest version that fits. Written here (after Project Nayuki's QR Code generator, MIT) so the console needs no
new package; tests/test_qr.py checks the result with a real decoder."""

# Error-correction codewords per block, and blocks, by version (index 0 unused), for level M.
_ECC_PER_BLOCK = [-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24, 28, 28, 26, 26, 26, 26, 28, 28, 28,
                  28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28, 28]
_BLOCKS = [-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10, 10, 11, 13, 14, 16, 17, 17, 18, 20, 21, 23, 25, 26, 28,
           29, 31, 33, 35, 37, 38, 40, 43, 45, 47, 49]
_ECL_BITS = 0   # level M's format bits


def _raw_modules(ver):
    n = (16 * ver + 128) * ver + 64
    if ver >= 2:
        align = ver // 7 + 2
        n -= (25 * align - 10) * align - 55
        if ver >= 7:
            n -= 36
    return n


def _data_codewords(ver):
    return _raw_modules(ver) // 8 - _ECC_PER_BLOCK[ver] * _BLOCKS[ver]


def _rs_divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _rs_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _rs_mul(root, 0x02)
    return result


def _rs_remainder(data, divisor):
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _rs_mul(coef, factor)
    return result


def _rs_mul(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _alignment_positions(ver):
    if ver == 1:
        return []
    num = ver // 7 + 2
    step = 26 if ver == 32 else (ver * 4 + num * 2 + 1) // (num * 2 - 2) * 2
    size = ver * 4 + 17
    result = [size - 7 - i * step for i in range(num - 1)] + [6]
    return list(reversed(result))


class _Qr:
    def __init__(self, ver, codewords):
        self.ver, self.size = ver, ver * 4 + 17
        self.mod = [[False] * self.size for _ in range(self.size)]
        self.fn = [[False] * self.size for _ in range(self.size)]
        self._function_patterns()
        self._draw_codewords(self._interleave(codewords))
        best, best_pen = 0, None
        for mask in range(8):
            self._apply_mask(mask)
            self._format_bits(mask)
            pen = self._penalty()
            if best_pen is None or pen < best_pen:
                best, best_pen = mask, pen
            self._apply_mask(mask)   # undo (xor)
        self._apply_mask(best)
        self._format_bits(best)

    def _set(self, x, y, dark):
        self.mod[y][x], self.fn[y][x] = dark, True

    def _function_patterns(self):
        s = self.size
        for i in range(s):
            self._set(6, i, i % 2 == 0)
            self._set(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (s - 4, 3), (3, s - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < s and 0 <= y < s:
                        self._set(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = _alignment_positions(self.ver)
        n = len(pos)
        for i in range(n):
            for j in range(n):
                if (i == 0 and j == 0) or (i == 0 and j == n - 1) or (i == n - 1 and j == 0):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self._set(pos[i] + dx, pos[j] + dy, max(abs(dx), abs(dy)) != 1)
        self._format_bits(0)
        if self.ver >= 7:
            rem = self.ver
            for _ in range(12):
                rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
            bits = self.ver << 12 | rem
            for i in range(18):
                bit = (bits >> i) & 1 == 1
                a, b = s - 11 + i % 3, i // 3
                self._set(a, b, bit)
                self._set(b, a, bit)

    def _format_bits(self, mask):
        data = _ECL_BITS << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        s = self.size
        for i in range(6):
            self._set(8, i, (bits >> i) & 1 == 1)
        self._set(8, 7, (bits >> 6) & 1 == 1)
        self._set(8, 8, (bits >> 7) & 1 == 1)
        self._set(7, 8, (bits >> 8) & 1 == 1)
        for i in range(9, 15):
            self._set(14 - i, 8, (bits >> i) & 1 == 1)
        for i in range(8):
            self._set(s - 1 - i, 8, (bits >> i) & 1 == 1)
        for i in range(8, 15):
            self._set(8, s - 15 + i, (bits >> i) & 1 == 1)
        self._set(8, s - 8, True)

    def _interleave(self, data):
        ver = self.ver
        nblocks, blockecc = _BLOCKS[ver], _ECC_PER_BLOCK[ver]
        raw = _raw_modules(ver) // 8
        short_blocks = nblocks - raw % nblocks
        short_len = raw // nblocks
        blocks, k, div = [], 0, _rs_divisor(blockecc)
        for i in range(nblocks):
            dat = data[k: k + short_len - blockecc + (0 if i < short_blocks else 1)]
            k += len(dat)
            ecc = _rs_remainder(dat, div)
            if i < short_blocks:
                dat = dat + [0]
            blocks.append(dat + ecc)
        result = []
        for i in range(len(blocks[0])):
            for j, blk in enumerate(blocks):
                if i != short_len - blockecc or j >= short_blocks:
                    result.append(blk[i])
        return result

    def _draw_codewords(self, data):
        s, i = self.size, 0
        right = s - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(s):
                for j in range(2):
                    x = right - j
                    upward = (right + 1) & 2 == 0
                    y = s - 1 - vert if upward else vert
                    if not self.fn[y][x] and i < len(data) * 8:
                        self.mod[y][x] = (data[i >> 3] >> (7 - (i & 7))) & 1 == 1
                        i += 1
            right -= 2

    def _apply_mask(self, mask):
        tests = [lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
                 lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
                 lambda x, y: x * y % 2 + x * y % 3 == 0, lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
                 lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0]
        t = tests[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self.fn[y][x] and t(x, y):
                    self.mod[y][x] = not self.mod[y][x]

    def _penalty(self):
        """A simplified penalty (runs, 2x2 blocks, balance): enough to avoid the worst masks."""
        s, m, pen = self.size, self.mod, 0
        for grid in (m, [list(c) for c in zip(*m)]):
            for row in grid:
                run, prev = 0, None
                for v in row:
                    if v == prev:
                        run += 1
                        if run == 5:
                            pen += 3
                        elif run > 5:
                            pen += 1
                    else:
                        run, prev = 1, v
        for y in range(s - 1):
            for x in range(s - 1):
                if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                    pen += 3
        dark = sum(v for row in m for v in row)
        total = s * s
        pen += (abs(dark * 20 - total * 10) + total - 1) // total * 10
        return pen


def matrix(text):
    """The QR code for `text` (UTF-8, byte mode, level M) as rows of booleans (True: dark)."""
    data = text.encode()
    for ver in range(1, 41):
        cap = _data_codewords(ver) * 8
        count_bits = 8 if ver < 10 else 16
        used = 4 + count_bits + len(data) * 8
        if used <= cap:
            break
    else:
        raise ValueError("too long for a QR code")
    bits = [0, 1, 0, 0] + [(len(data) >> i) & 1 for i in reversed(range(count_bits))]
    for b in data:
        bits += [(b >> i) & 1 for i in reversed(range(8))]
    bits += [0] * min(4, cap - len(bits))
    bits += [0] * (-len(bits) % 8)
    pad = 0xEC
    while len(bits) < cap:
        bits += [(pad >> i) & 1 for i in reversed(range(8))]
        pad ^= 0xEC ^ 0x11
    codewords = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    return _Qr(ver, codewords).mod


def svg(text, size=168, border=4):
    """The QR code as an inline SVG (dark modules as one path), `size` px square, with a quiet zone of `border`
    modules."""
    m = matrix(text)
    n = len(m) + 2 * border
    path = "".join(f"M{x + border},{y + border}h1v1h-1z" for y, row in enumerate(m) for x, v in enumerate(row) if v)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" width="{size}" height="{size}" '
            f'shape-rendering="crispEdges" role="img" aria-label="QR code"><rect width="{n}" height="{n}" fill="#fff"/>'
            f'<path d="{path}" fill="#000"/></svg>')
