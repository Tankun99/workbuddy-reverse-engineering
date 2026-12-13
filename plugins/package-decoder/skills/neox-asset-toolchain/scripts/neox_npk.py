# -*- coding: utf-8 -*-
"""
NeoX NPK 解包器（《星际猎人》= 无尽拉格朗日同源内核）

文件头 0x18 字节：魔数 'NXPK'(0x00)、文件数(0x04, III)、索引偏移(0x14, III)
索引条目 28 字节：<IIIQHHI> = dataOff, packed, size, hash(Q), f1(H), f2(H), nameOff
名字表：索引区内 'NXFN' 魔数 + 16 字节起，null 分隔的明文路径

数据块：整块前 min(128, packed) 字节与滚动密钥 (0x97+i)&0xFF 异或，
        其余为明文 Zstandard 帧（解压后长度 == size）
"""
import struct, os, sys
import zstandard as zstd

ROOT = r"E:\t-game\apk\星际猎人"
NPKS = ["res_%d.npk" % i for i in range(1, 7)]
XOR_LEN = 128

_D = zstd.ZstdDecompressor()


def load_index(path):
    """返回 (fh, entries, names)；fh 由调用方关闭"""
    fh = open(path, 'rb')
    head = fh.read(0x18)
    if head[:4] != b'NXPK':
        fh.close()
        return None, None, None
    cnt = struct.unpack('<I', head[0x04:0x08])[0]
    idx = struct.unpack('<I', head[0x14:0x18])[0]
    fh.seek(idx)
    reg = fh.read()
    ents = [struct.unpack('<IIIQHHI', reg[4 + k * 28: 4 + (k + 1) * 28]) for k in range(cnt)]
    p = reg.find(b'NXFN')
    names = [n for n in reg[p + 16:].split(b'\x00') if n] if p >= 0 else []
    return fh, ents, names


def decode(raw):
    """解密并解压单个数据块"""
    d = bytearray(raw)
    for i in range(min(XOR_LEN, len(d))):
        d[i] ^= ((0x97 + i) & 0xFF)
    try:
        return _D.decompress(bytes(d), max_output_size=1 << 28)
    except Exception:
        return None


def read_entry(fh, e):
    fh.seek(e[0])
    return decode(fh.read(e[1]))


def iter_all(npk_name, pred):
    """遍历某个 npk，pred(name_str, entry) 为真时产出 (idx, name, entry, data)"""
    fh, ents, names = load_index(os.path.join(ROOT, npk_name))
    if fh is None:
        return
    try:
        for k, nm in enumerate(names):
            s = nm.decode('utf-8', 'replace')
            if pred(s, ents[k]):
                yield k, s, ents[k], read_entry(fh, ents[k])
    finally:
        fh.close()


if __name__ == '__main__':
    want = sys.argv[1]
    outdir = sys.argv[2] if len(sys.argv) > 2 else None
    if outdir:
        os.makedirs(outdir, exist_ok=True)
    n = 0
    for npk in NPKS:
        for k, s, e, data in iter_all(npk, lambda s, e: want.lower() in s.lower()):
            tag = ('len=%d' % len(data)) if data is not None else 'FAIL'
            print("%-9s idx=%-7d %-9s %s" % (npk, k, tag, s))
            if outdir and data is not None:
                open(os.path.join(outdir, s.replace('\\', '_')), 'wb').write(data)
            n += 1
    print("共 %d 条" % n)
