# -*- coding: utf-8 -*-
"""解析 DDS 头部，判定像素格式"""
import struct, os, sys, glob

FOURCC = {b'DXT1': 'DXT1', b'DXT3': 'DXT3', b'DXT5': 'DXT5', b'DX10': 'DX10',
          b'ATI1': 'BC4U', b'ATI2': 'BC5U', b'BC4U': 'BC4U', b'BC5U': 'BC5U',
          b'\x00\x00\x00\x00': 'UNCOMPRESSED'}
DDS_MASK = {0x10: 'DDPF_ALPHAPIXELS', 0x1: 'DDPF_ALPHAPIXELS', 0x40: 'DDPF_RGB', 0x4: 'DDPF_FOURCC',
            0x20000: 'DDPF_LUMINANCE', 0x200: 'DDPF_YUV'}


def parse(path):
    b = open(path, 'rb').read(148)
    if b[:4] != b'DDS ':
        return None
    (size, flags, h, w, pitch, depth, mips) = struct.unpack('<7I', b[4:32])
    (pf_size, pf_flags, fourcc, bits) = struct.unpack('<4I', b[76:92])
    r, g, bl, a = struct.unpack('<4I', b[92:108])
    caps, caps2 = struct.unpack('<2I', b[108:116])
    info = dict(size=size, flags=flags, w=w, h=h, pitch=pitch, depth=depth, mips=mips,
                pf_size=pf_size, pf_flags=pf_flags, fourcc=fourcc, bits=bits,
                rmask=r, gmask=g, bmask=bl, amask=a, caps=caps, caps2=caps2)
    if fourcc == 0x30315844:  # 'DX10'
        dxgi, dim, misc, arr, m2 = struct.unpack('<5I', b[128:148])
        info['dxgi'] = dxgi
    return info


if __name__ == '__main__':
    root = sys.argv[1] if len(sys.argv) > 1 else r"E:\t-game\apk\星际猎人\_out\model_c_carrier_h_001\textures"
    for f in sorted(glob.glob(os.path.join(root, '*.dds'))):
        i = parse(f)
        if not i:
            print("NOT DDS", os.path.basename(f)); continue
        fc = i['fourcc']
        name = None
        if fc:
            name = FOURCC.get(struct.pack('<I', fc), hex(fc))
        print("%-34s %4dx%-5d mips=%-2d bits=%-2d fourcc=%-14s pfFlags=0x%x dxgi=%s" % (
            os.path.basename(f), i['w'], i['h'], i['mips'], i['bits'],
            name or '-', i['pf_flags'], i.get('dxgi', '')))
