# -*- coding: utf-8 -*-
"""Python 3.11 marshal 反序列化器（只用于读取常量，不还原代码对象）"""
import struct

class R:
    def __init__(self, b):
        self.b = b; self.i = 0; self.refs = []

    def byte(self):
        v = self.b[self.i]; self.i += 1; return v

    def u32(self):
        v = struct.unpack_from('<I', self.b, self.i)[0]; self.i += 4; return v

    def i32(self):
        v = struct.unpack_from('<i', self.b, self.i)[0]; self.i += 4; return v

    def f64(self):
        v = struct.unpack_from('<d', self.b, self.i)[0]; self.i += 8; return v

    def obj(self, depth=0):
        if depth > 60:
            return None
        p = self.i
        if p >= len(self.b):
            return None
        t = self.b[p]; self.i = p + 1
        ref = t & 0x80
        c = chr(t & 0x7F)
        idxpos = None
        if ref:
            idxpos = len(self.refs)
            self.refs.append(None)

        def done(v):
            if ref:
                self.refs[idxpos] = v
            return v

        if c == '0':   return done(None)
        if c == 'N':   return done(None)
        if c == 'T':   return done(True)
        if c == 'F':   return done(False)
        if c == 'S':   return done(StopIteration)
        if c == '.':   return done(Ellipsis)
        if c == 'i':   return done(self.i32())
        if c == 'I':   v = struct.unpack_from('<q', self.b, self.i)[0]; self.i += 8; return done(v)
        if c == 'g':   return done(self.f64())
        if c == 'f':
            n = self.u32(); s = self.b[self.i:self.i + n]; self.i += n
            return done(float(s))
        if c == 'y':
            re = self.f64(); im = self.f64(); return done(complex(re, im))
        if c == 'x':
            n = self.u32(); s = self.b[self.i:self.i + n]; self.i += n
            return done(complex(s.replace('(', '').replace(')', '')))
        if c == 'l':
            n = self.i32(); sign = -1 if n < 0 else 1; n = abs(n)
            v = 0
            for k in range(n):
                v |= struct.unpack_from('<H', self.b, self.i + 2 * k)[0] << (15 * k)
            self.i += 2 * n
            return done(sign * v)
        if c in ('s',):                       # bytes (TYPE_STRING)
            n = self.u32(); v = self.b[self.i:self.i + n]; self.i += n; return done(v)
        if c in ('t', 'u', 'a', 'A'):
            n = self.u32(); v = self.b[self.i:self.i + n]; self.i += n
            try: v = v.decode('utf-8')
            except Exception: v = v.decode('utf-8', 'replace')
            return done(v)
        if c in ('z', 'Z'):
            n = self.byte(); v = self.b[self.i:self.i + n]; self.i += n
            try: v = v.decode('utf-8')
            except Exception: v = v.decode('utf-8', 'replace')
            return done(v)
        if c == 'r':
            k = self.u32()
            return self.refs[k] if k < len(self.refs) else None
        if c == ')':                          # small tuple
            n = self.byte()
            items = [self.obj(depth + 1) for _ in range(n)]
            return done(tuple(items))
        if c == '(':
            n = self.u32()
            items = [self.obj(depth + 1) for _ in range(n)]
            return done(tuple(items))
        if c == '[':
            n = self.u32()
            items = [self.obj(depth + 1) for _ in range(n)]
            return done(items)
        if c == '{':
            d = {}
            while True:
                k = self.obj(depth + 1)
                if k is None and self.b[self.i - 1] == ord('0'):
                    break
                v = self.obj(depth + 1)
                d[k] = v
            return done(d)
        if c == '<' or c == '>':
            n = self.u32()
            items = [self.obj(depth + 1) for _ in range(n)]
            return done(set(items))
        if c == 'c':                          # code object (Python 3.12+)
            for _ in range(5):                # argcount,posonly,kwonly,stacksize,flags
                self.i32()
            code = self.obj(depth + 1)        # bytes
            consts = self.obj(depth + 1)      # ← 我们要的
            for _ in range(6):                # names, localsplusnames, localspluskinds,
                self.obj(depth + 1)           # filename, name, qualname(3.12+)
            self.i32()                        # firstlineno
            self.obj(depth + 1)               # linetable
            self.obj(depth + 1)               # exceptiontable
            return done(('CODE', code, consts))
        # 未知类型：无法恢复，标记失败
        raise ValueError("unknown marshal type %r (0x%02x) at %d" % (c, t, self.i - 1))


def load_file(path):
    b = open(path, 'rb').read()
    r = R(b)
    return r.obj()


def walk_consts(code, out):
    """递归收集 code object 的所有常量"""
    if not isinstance(code, tuple) or not code or code[0] != 'CODE':
        return
    consts = code[2]
    if not isinstance(consts, tuple):
        return
    for c in consts:
        out.append(c)
        walk_consts(c, out)
