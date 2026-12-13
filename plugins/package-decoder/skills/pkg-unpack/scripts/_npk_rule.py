# -*- coding: utf-8 -*-
"""确定 NPK 块的 XOR 与解压规则：对多种文件做穷举，用 textness / CRC / size 命中"""
import struct, os, zlib, lzma, bz2, io, sys
import lz4.block, zstandard as zstd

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


def get(p, e):
    dataOff, packed, size, h, f1, f2, nameOff = e
    with open(p, 'rb') as fh:
        fh.seek(dataOff)
        return fh.read(packed)


def unxor(raw, start, key0, full=True, nbytes=None):
    d = bytearray(raw)
    s = start
    lim = len(d) if full else min(s + (nbytes or 0), len(d))
    for i in range(s, lim):
        d[i] ^= (key0 + (i - s)) & 0xFF
    return bytes(d)


def textness(b):
    if not b:
        return 0.0
    p = sum(1 for c in b if 32 <= c < 127 or c in (9, 10, 13) or c >= 0xC0 or c == 0)
    return p / len(b)


DECS = [
    ("zlib", lambda b: zlib.decompress(b)),
    ("deflate", lambda b: zlib.decompress(b, -15)),
    ("gzip", lambda b: zlib.decompress(b, 31)),
    ("lzma", lambda b: lzma.decompress(b)),
    ("bz2", lambda b: bz2.decompress(b)),
    ("lz4b", lambda b: lz4.block.decompress(b)),
    ("lz4b_hc", lambda b: lz4.block.decompress(b)),
    ("zstd", lambda b: zstd.ZstdDecompressor().decompress(b)),
    ("zstd_ml", lambda b: zstd.ZstdDecompressor().decompress(b, max_output_size=1 << 26)),
]

targets = sys.argv[1:] or ["tb_cfg_ship_bg", "tb_cfg_ship_type", "tb_cfg_ship.txt"]

for npk in NPKS:
    p = os.path.join(ROOT, npk)
    entries, names = load(p)
    for k, nm in enumerate(names):
        s = nm.decode('utf-8', 'replace')
        if any(t in s for t in targets):
            e = entries[k]
            raw = get(p, e)
            print("\n### %s :: %s (flag=0x%02x packed=%d size=%d)" % (npk, s, raw[4], e[1], e[2]))
            for start in range(5, 13):
                for key0 in (0xA0, 0xA1):
                    dec = unxor(raw, start, key0)
                    # 直接文本判定
                    tn = textness(dec[9:60])
                    if tn > 0.9:
                        print("   [xor start=%d key0=%02x] 明文片段: %r" % (start, key0, dec[9:80]))
                    for dn, fn in DECS:
                        try:
                            o = fn(dec[9:])
                            if len(o) == e[2] or textness(o[:64]) > 0.9:
                                print("   [xor start=%d key0=%02x + %s] -> len=%d (size=%d) head=%r" %
                                      (start, key0, dn, len(o), e[2], o[:60]))
                        except Exception:
                            pass
