# -*- coding: utf-8 -*-
"""定位指定文件名的 NPK 条目，dump 块头与前若干字节，尝试多种解码/解压"""
import struct, os, sys, zlib, lzma, bz2, io

ROOT = r"E:\t-game\apk\星际猎人"
NPKS = ["res_%d.npk" % i for i in range(1, 7)]


def load(f):
    with open(f, 'rb') as fh:
        head = fh.read(0x18)
        idx_off = struct.unpack('<I', head[0x14:0x18])[0]
        count = struct.unpack('<I', head[0x04:0x08])[0]
        fh.seek(idx_off)
        region = fh.read()
        entries = [struct.unpack('<IIIQHHI', region[4 + k * 28: 4 + (k + 1) * 28]) for k in range(count)]
        nxfn = region.find(b'NXFN')
        names = [n for n in region[nxfn + 16:].split(b'\x00') if n]
    return entries, names


def block(f, off):
    with open(f, 'rb') as fh:
        fh.seek(off)
        return fh.read(4096)


def try_decode(raw):
    outs = []
    # 模式A: 前N字节 XOR (0xA1+i)
    for n in (118, 128, 0):
        d = bytearray(raw)
        m = n if n else len(d)
        for i in range(min(m, len(d))):
            d[i] ^= (0xA1 + i) & 0xFF
        outs.append(("xorA n=%s" % (n or 'all'), bytes(d)))
    # 模式B: 从 start 起 XOR (0xA0+j)
    for start in (9, 10):
        d = bytearray(raw)
        for i in range(start, len(d)):
            d[i] ^= (0xA0 + (i - start)) & 0xFF
        outs.append(("xorB start=%d" % start, bytes(d)))
    return outs


target = sys.argv[1] if len(sys.argv) > 1 else "tb_cfg_ship"

for npk in NPKS:
    p = os.path.join(ROOT, npk)
    entries, names = load(p)
    for k, nm in enumerate(names):
        s = nm.decode('utf-8', 'replace')
        if target.lower() in s.lower():
            e = entries[k]
            dataOff, packed, size, h, f1, f2, nameOff = e
            print("\n### %s :: %s" % (npk, s))
            print("   index=%d dataOff=0x%x packed=%d size=%d f1=0x%x f2=0x%x" % (k, dataOff, packed, size, f1, f2))
            raw = block(p, dataOff)
            print("   raw[:24] = %s" % raw[:24].hex(' '))
            for tag, dec in try_decode(raw):
                print("   [%s] %s" % (tag, dec[:40].hex(' ')))
                # 尝试解压
                for dname, fn in (("zlib", lambda b: zlib.decompress(b)),
                                  ("deflate", lambda b: zlib.decompress(b, -15)),
                                  ("gzip", lambda b: zlib.decompress(b, 31)),
                                  ("lzma", lambda b: lzma.decompress(b)),
                                  ("bz2", lambda b: bz2.decompress(b))):
                    try:
                        o = fn(dec[:packed] if packed < len(dec) else dec)
                        print("      -> %s OK len=%d" % (dname, len(o)))
                    except Exception:
                        pass
