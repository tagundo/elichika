"""Compare one function in two game images.

Two builds of one source differ in addresses only: branch targets, ADRP pages
and the offset that completes an ADRP. Those are taken out of the instruction
words; every other bit has to match. The linker may also turn an ADRP that a
register still holds, or one whose target is near, into NOP. So the page itself is
not compared, but every address made from it. What was taken out is then compared
by what it is: a method, an Objective-C selector, a class, a text, the content of a usage list."""
import functools
import hashlib
import struct

from region_image import branch, signed


def normal(image, start, end):
    """(tokens, references) of the code at start..end. A reference is (index of the word, kind, address)."""
    words = struct.unpack(f'<{(end - start) // 4}I', image.read(start, (end - start) // 4 * 4))
    tokens, references, pages = [], [], {}
    arriving, kept, ended = {}, {}, False                            # pages by branch target; the last ones before an end
    for i, word in enumerate(words):
        pc = start + 4 * i
        rd, rn = word & 31, word >> 5 & 31
        if ended:
            pages, ended = dict(arriving.get(i, kept)), False
        elif i in arriving:
            pages = arriving[i] | pages
        jump = None
        if word & 0xFF000000 == 0x54000000 or word & 0x7E000000 == 0x34000000:
            jump = i + signed(word >> 5 & 0x7FFFF, 19)               # B.cond, CBZ
        elif word & 0x7E000000 == 0x36000000:
            jump = i + signed(word >> 5 & 0x3FFF, 14)                # TBZ
        elif word & 0xFC000000 == 0x14000000:
            jump = i + signed(word & 0x3FFFFFF, 26)
            ended = True
        if jump is not None and jump > i:
            arriving[jump] = arriving.get(jump, {}) | pages
        if ended or word & 0xFFDFFC1F == 0xD61F0000 or word == 0xD65F03C0:           # B, BR, RET
            kept, ended = arriving[max(arriving)] if arriving else pages, True
        if word & 0x7C000000 == 0x14000000:                          # B, BL
            target = branch(pc, word)
            if start <= target < end:
                tokens.append(('b', word >> 26, target - start))
            else:
                tokens.append(('b', word >> 26, 'out'))
                references.append((i, 'call', target))
            if word >> 31:                                           # a call keeps x19..x28 only
                pages = {r: p for r, p in pages.items() if 19 <= r <= 28}
            continue
        if word == 0xD503201F:                                       # NOP
            tokens.append('page')
            continue
        if word & 0x1F000000 == 0x10000000:                          # ADR, ADRP
            value = signed((word >> 5 & 0x7FFFF) << 2 | word >> 29 & 3, 21)
            if word >> 31:
                pages[rd] = (pc & ~4095) + (value << 12)
                tokens.append('page')
            else:
                pages.pop(rd, None)
                tokens.append(('address', rd))
                references.append((i, 'data', pc + value))
            continue
        if word & 0x3B000000 == 0x18000000:                          # LDR Rt, near address
            vector, size = word >> 26 & 1, word >> 30
            tokens.append(('mem', vector, *{0: (2, 1), 1: (3, 1), 2: (0, 3) if vector else (2, 2), 3: (3, 2)}[size], rd))
            references.append((i, 'data', pc + 4 * signed(word >> 5 & 0x7FFFF, 19)))
            if not vector:
                pages.pop(rd, None)
            continue
        if word & 0xFFC00000 == 0x91000000 and rn in pages:          # ADD Rd, Rn, #low
            tokens.append(('address', rd))
            references.append((i, 'data', pages[rn] + (word >> 10 & 0xFFF)))
            pages.pop(rd, None)
            continue
        if word & 0x3B000000 == 0x39000000 and rn in pages:          # LDR/STR (unsigned offset)
            vector, size, opc = word >> 26 & 1, word >> 30, word >> 22 & 3
            scale = 4 if vector and opc & 2 else size
            tokens.append(('mem', vector, size, opc, rd))
            references.append((i, 'data', pages[rn] + ((word >> 10 & 0xFFF) << scale)))
            if opc and not vector:
                pages.pop(rd, None)
            continue
        tokens.append(word)
        # Any other result register no longer holds a page. Stores and branches have none.
        memory, floating = word >> 25 & 5 == 4, word >> 25 & 7 == 7
        if memory:
            result = word >> 22 & 3 and not word >> 26 & 1
        elif floating:
            result = word & 0x5F20FC00 == 0x1E200000                 # FMOV, FCVT* to a general register
        else:
            result = word & 0x1C000000 != 0x14000000
        if result:
            pages.pop(rd, None)
            if word & 0x3A400000 == 0x28400000:                      # LDP
                pages.pop(word >> 10 & 31, None)
    return tokens, references


class Reader:
    """An image with names for its addresses."""

    def __init__(self, image):
        self.image = image
        self.selectors = {}
        for (cls, sign, selector), (code, _) in image.objc.items():
            self.selectors.setdefault(code, []).append(f'{sign}[{cls} {selector}]')
        self.normal = functools.lru_cache(None)(lambda start: normal(image, start, image.bounds(start)))

    def names(self, code):
        """Every name of the function at an address, or ()."""
        image = self.image
        return tuple(sorted([image.label(m) for m in image.by_address.get(code, ())] + image.closed[1].get(code, []) +
                            self.selectors.get(code, [])))

    @functools.lru_cache(None)
    def data(self, va):
        """What lies at a data address, or None when that has no name."""
        image = self.image
        if va in getattr(image, 'cells', {}):
            return image.usage_text(image.cells[va])
        if image.executable(va):                                     # a function handed on by its address
            names = self.names(va)
            return 'function ' + names[0] if names else None
        for (segment, section), (start, size) in image.sections.items():
            if not start <= va < start + size:
                continue
            if section in ('__cstring', '__objc_methname', '__oslogstring'):
                return 'text ' + image.text(va)
            if section == '__objc_selrefs':
                return 'selector ' + image.text(image.ptr(va))
            if section == '__cfstring':
                return 'text ' + image.text(image.ptr(va + 16))
            if section == '__objc_classrefs' and image.ptr(va):
                return 'Objective-C class ' + image.text(image.ptr((image.ptr(image.ptr(va) + 32) & ~7) + 24))
            if segment == '__TEXT' and va % 4 == 0:
                # The number of a usage list is a constant; what matters is what the list fills in.
                value = image.unpack('<I', va)[0]
                return ('constant', value)
        return None

    def constant_list(self, value):
        """The content of a usage list as one short text."""
        image = self.image
        if not 0 < value < image.usage_lists():
            return None
        return 'usage list ' + hashlib.sha256('\n'.join(sorted(image.usage_list(value).values())).encode()).hexdigest()[:16]


def pairs(a, start_a, b, start_b):
    """None when the normalised code differs, else what was taken out, in pairs: [(offset, kind, x, y)]."""
    end_a, end_b = a.image.bounds(start_a), b.image.bounds(start_b)
    if not end_a or not end_b or end_a - start_a != end_b - start_b:
        return None
    (ta, ra), (tb, rb) = a.normal(start_a), b.normal(start_b)
    return [(4 * i, kind, x, y) for (i, kind, x), (_, _, y) in zip(ra, rb)] if ta == tb else None


def compare(a, start_a, b, start_b):
    """(same code, references named alike, unnamed references, references named differently)."""
    found = pairs(a, start_a, b, start_b)
    if found is None:
        return False, 0, [], []
    named, unnamed, wrong = 0, [], []
    for offset, kind, x, y in found:
        if kind == 'call':
            p, q = a.names(x), b.names(y)
        else:
            p, q = a.data(x), b.data(y)
            if isinstance(p, tuple) and isinstance(q, tuple) and p != q:
                p, q = a.constant_list(p[1]), b.constant_list(q[1])
        if not p and not q:
            unnamed.append((offset, kind, x, y))
        elif p == q or kind == 'call' and set(p) & set(q):
            named += 1
        else:
            wrong.append((offset, kind, p, q))
    return True, named, unnamed, wrong


class Match:
    """Find the counterpart of an address of image a in image b, with the reasons."""

    def __init__(self, a, b):
        self.a, self.b = a, b

    @functools.cached_property
    def by_size(self):
        """{size: [start]} of the functions of both images."""
        result = []
        for reader in (self.a, self.b):
            sizes = {}
            starts = reader.image.functions
            for start, end in zip(starts, starts[1:]):
                if reader.image.executable(start):
                    sizes.setdefault(end - start, []).append(start)
            result.append(sizes)
        return result

    @functools.lru_cache(None)
    def by_name(self, start):
        """The function of the same name; only when that name leads to one place in b."""
        names = set(self.a.names(start))
        if not names:
            return None
        image, found = self.b.image, set()
        for name in names:
            found |= {image.address(m) for m in image.by_label.get(name, ())} - {0}
            if name in image.closed[0]:
                found.add(image.closed[0][name])
        for (cls, sign, selector), (code, _) in image.objc.items():
            if f'{sign}[{cls} {selector}]' in names:
                found.add(code)
        return found.pop() if len(found) == 1 else None

    @functools.lru_cache(None)
    def by_code(self, start):
        """The only function of b with this code, when a has it only once as well."""
        image = self.a.image
        size = image.bounds(start) - start
        if size < 32:
            return None
        wanted = self.a.normal(start)[0]
        if sum(self.a.normal(x)[0] == wanted for x in self.by_size[0].get(size, ())) != 1:
            return None
        found = [y for y in self.by_size[1].get(size, ()) if self.b.normal(y)[0] == wanted]
        return found[0] if len(found) == 1 else None

    def callers(self, reader, start):
        """[(function, offset of the branch)] of every direct branch to a function."""
        rows = []
        for at, _ in reader.image.branches.get(start, ()):
            owner = reader.image.function(at)
            if owner != start:
                rows.append((owner, at - owner))
        return rows

    @functools.lru_cache(None)
    def by_callers(self, start, depth=3):
        """What the counterparts of the callers branch to at the same offset: (address, number of callers that agree)."""
        votes = {}
        for owner, offset in self.callers(self.a, start)[:400]:
            other = self.by_name(owner) or self.by_code(owner)
            if not other and depth and len(self.callers(self.a, owner)) < 40:
                other = (self.by_callers(owner, depth - 1) or (None,))[0]
            if not other:
                continue
            for at, _, x, y in pairs(self.a, owner, self.b, other) or ():
                if at == offset and x == start:
                    votes[y] = votes.get(y, 0) + 1
        return max(votes.items(), key=lambda v: v[1]) if len(votes) == 1 else None

    @functools.lru_cache(None)
    def function(self, start):
        """(address in b, {reason: value}) of a function; every reason that exists has to give the same address."""
        reasons = {'name': self.by_name(start), 'code': self.by_code(start)}
        calls = self.by_callers(start)
        reasons['callers'] = calls and calls[0]
        found = {x for x in reasons.values() if x}
        if len(found) != 1:
            raise ValueError(f'{start:#x}: no single counterpart ({reasons})')
        address, = found
        same, named, unnamed, wrong = compare(self.a, start, self.b, address)
        return address, dict(by=[k for k, v in reasons.items() if v], callers_that_agree=calls[1] if calls else 0, same_code=same,
                             references_named_alike=named, references_without_a_name=len(unnamed), references_named_otherwise=wrong)
