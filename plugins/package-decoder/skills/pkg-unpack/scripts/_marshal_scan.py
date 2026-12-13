# -*- coding: utf-8 -*-
"""从 marshal(code object) 流中按顺序提取字符串与数值常量"""
import struct, sys

def extract(path, limit=400):
    b = open(path, 'rb').read()
    out = []
    i = 0
    n = len(b)
    while i < n:
        t = b[i]
        ref = t & 0x80
        tc = chr(t & 0x7F)
        j = i + 1
        try:
            if tc in ('s', 't', 'u', 'a', 'A', 'Z'):          # 各种字符串
                if j + 4 > n: break
                ln = struct.unpack_from('<I', b, j)[0]; j += 4
                if 0 < ln < 0x100000 and j + ln <= n:
                    try:
                        s = b[j:j + ln].decode('utf-8')
                        if all(32 <= ord(c) < 127 or ord(c) > 0x2E80 or c in '\n\t' for c in s):
                            out.append(('S', s))
                    except Exception:
                        pass
                    i = j + ln
                    continue
            elif tc in ('z', 'Z'):                              # 短字符串(1字节长度)
                ln = b[j]; j += 1
                if j + ln <= n and ln > 0:
                    try:
                        out.append(('S', b[j:j + ln].decode('utf-8')))
                    except Exception:
                        pass
                    i = j + ln
                    continue
            elif tc == 'i':                                     # int32
                if j + 4 <= n:
                    v = struct.unpack_from('<i', b, j)[0]
                    out.append(('I', v)); i = j + 4; continue
            elif tc in ('g',):                                  # float64
                if j + 8 <= n:
                    out.append(('F', struct.unpack_from('<d', b, j)[0])); i = j + 8; continue
            elif tc == 'y':                                     # float32?/ref
                if j + 4 <= n:
                    out.append(('F', struct.unpack_from('<f', b, j)[0])); i = j + 4; continue
            elif tc in ('r',):                                  # ref (u32)
                i = j + 4; continue
            elif tc in ('N', 'T', 'F', ')', '('):               # None/True/False/小元组/列表头
                i = j; continue
        except Exception:
            pass
        i = j if j > i else i + 1
    return out

if __name__ == '__main__':
    p = sys.argv[1]
    lim = int(sys.argv[2]) if len(sys.argv) > 2 else 400
    items = extract(p, lim)
    print("共提取 %d 项" % len(items))
    for k, v in items[:lim]:
        print("  %s %r" % (k, v))
