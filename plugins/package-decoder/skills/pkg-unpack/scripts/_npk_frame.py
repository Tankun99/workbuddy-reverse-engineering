# -*- coding: utf-8 -*-
"""按 zstd 帧结构递推 NPK 块的真实 XOR 长度（= 帧长），再解压"""
import os, struct, sys
import zstandard as zstd

ROOT = r"E:\t-game\apk\星际猎人"
NPKS = ["res_%d.npk" % i for i in range(1, 7)]
_D = zstd.ZstdDecompressor()


def frame_len(raw):
    """递推求出 zstd 帧长度；raw 为已按 key=0x97+i 解密的数据（可逐步加长）"""
    d = bytearray(raw)
    L = 0

    def need(n):
        nonlocal L
        if n <= L:
            return
        if n > len(d):
            raise ValueError('out of range')
        for i in range(L, n):
            d[i] ^= ((0x97 + i) & 0xFF)
        L = n

    need(5)
    if bytes(d[:4]) != b'\x28\xb5\x2f\xfd':
        return None
    fhd = d[4]
    if fhd & 0x08:                      # reserved bit
        return None
    single = (fhd >> 5) & 1
    did = fhd & 3
    fcs = (fhd >> 6) & 3
    p = 5
    if not single:
        need(p + 1); p += 1             # Window_Descriptor
    if did:
        need(p + (1, 2, 4)[did - 1]); p += (1, 2, 4)[did - 1]
    if fcs == 0:
        if single:
            need(p + 1); p += 1
    else:
        need(p + (2, 4, 8)[fcs - 1]); p += (2, 4, 8)[fcs - 1]
    # 逐块推进
    guard = 0
    while True:
        guard += 1
        if guard > 200000:
            return None
        need(p + 3)
        h = d[p] | (d[p + 1] << 8) | (d[p + 2] << 16)
        last = h & 1
        btype = (h >> 1) & 3
        bsize = h >> 3
        if btype == 3:
            return None
        p += 3
        if btype == 0:
            need(p + bsize); p += bsize
        elif btype == 1:
            need(p + 1); p += 1
        else:
            need(p + bsize); p += bsize
        if last:
            return p


def unpack(raw):
    fl = frame_len(raw)
    if fl is None:
        return None, None
    d = bytearray(raw[:fl])
    for i in range(fl):
        d[i] ^= ((0x97 + i) & 0xFF)
    try:
        return _D.decompress(bytes(d), max_output_size=1 << 28), fl
    except Exception as ex:
        return None, fl


def load_index(path):
    fh = open(path, 'rb')
    head = fh.read(0x18)
    if head[:4] != b'NXPK':
        fh.close(); return None
    cnt = struct.unpack('<I', head[0x04:0x08])[0]
    idx = struct.unpack('<I', head[0x14:0x18])[0]
    fh.seek(idx); reg = fh.read()
    ents = [struct.unpack('<IIIQHHI', reg[4 + k * 28: 4 + (k + 1) * 28]) for k in range(cnt)]
    p = reg.find(b'NXFN')
    names = [n for n in reg[p + 16:].split(b'\x00') if n] if p >= 0 else []
    return fh, ents, names


if __name__ == '__main__':
    tests = [
        ('res_4.npk', 'language\\zh_CN\\tb_cfg_ship.txt'),
        ('res_4.npk', 'language\\zh_CN\\tb_cfg_ship_bg.txt'),
        ('res_4.npk', 'language\\zh_CN\\tb_cfg_ship_type.txt'),
        ('res_5.npk', 'model\\ships\\c_carrier_h_001\\c_carrier_h_001.gim'),
        ('res_5.npk', 'model\\ships\\c_carrier_h_001\\c_carrier_h_001_bridge.lod'),
        ('res_3.npk', 'cocosui\\_resource\\texture\\img_blueprint\\model_new\\c_carrier_h_001_88301.png'),
    ]
    for npk, tgt in tests:
        fh, ents, names = load_index(os.path.join(ROOT, npk))
        for k, nm in enumerate(names):
            if nm.decode('utf-8', 'replace') == tgt:
                e = ents[k]; fh.seek(e[0]); raw = fh.read(e[1])
                o, fl = unpack(raw)
                print('%-52s packed=%-8d size=%-8d frameLen=%-8s -> %s' %
                      (tgt.split('\\')[-1], e[1], e[2], fl,
                       ('OK len=%d head=%s' % (len(o), o[:8].hex())) if o else 'FAIL'))
                break
        fh.close()
