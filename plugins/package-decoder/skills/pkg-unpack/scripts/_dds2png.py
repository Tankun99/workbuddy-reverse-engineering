# -*- coding: utf-8 -*-
"""
NeoX / DDS → PNG 转换器
支持 DXT1(BC1) / DXT3(BC3前身) / DXT5(BC3) / DX10 BC7(dxgi=98) / BC4 / BC5
只取 mip 0；同时输出一张 512px 预览图
"""
import struct, os

try:
    from PIL import Image
except Exception:                     # pragma: no cover
    Image = None

try:
    import texture2ddecoder as _t2d
except Exception:                     # pragma: no cover
    _t2d = None

BC_BLOCK = {'DXT1': 8, 'BC1': 8, 'BC4': 8, 'DXT3': 16, 'DXT5': 16, 'BC3': 16,
            'BC5': 16, 'BC7': 16}
DXGI_NAME = {70: 'BC1', 71: 'BC1', 72: 'BC1', 74: 'BC1', 77: 'BC3', 78: 'BC3',
             80: 'BC4', 83: 'BC5', 95: 'BC6H', 98: 'BC7', 99: 'BC7'}


def dds_info(path):
    with open(path, 'rb') as f:
        head = f.read(148)
    if head[:4] != b'DDS ' or len(head) < 128:
        return None
    size, flags, h, w, pitch, depth, mips = struct.unpack('<7I', head[4:32])
    pf_size, pf_flags, fourcc, bits = struct.unpack('<4I', head[76:92])
    fmt = None
    off = 128
    dxgi = None
    fc = struct.pack('<I', fourcc)
    if fc == b'DX10':
        dxgi = struct.unpack('<I', head[128:132])[0]
        fmt = DXGI_NAME.get(dxgi)
        off = 148
    elif fc in (b'DXT1', b'DXT3', b'DXT5'):
        fmt = fc.decode()
    else:
        fmt = 'RAW'
    return dict(w=w, h=h, mips=mips, fmt=fmt, fourcc=fc, dxgi=dxgi, data_off=off,
                bits=bits, flags=flags)


def decode_top(path):
    """返回 (w, h, RGBA bytes)；失败返回 None"""
    info = dds_info(path)
    if not info:
        return None
    w, h, fmt = info['w'], info['h'], info['fmt']
    with open(path, 'rb') as f:
        f.seek(info['data_off'])
        raw = f.read()
    if fmt in ('DXT1', 'DXT3', 'DXT5') and Image is not None:
        # Pillow 可直接读整个 DDS（含 mip），最省事
        try:
            im = Image.open(path)
            im.load()
            if im.size == (w, h):
                return im.convert('RGBA')
        except Exception:
            pass
    if _t2d is None or Image is None:
        return None
    bs = BC_BLOCK.get(fmt)
    if bs is None:
        return None
    n = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * bs
    data = raw[:n]
    fn = {'BC1': _t2d.decode_bc1, 'DXT1': _t2d.decode_bc1,
          'BC3': _t2d.decode_bc3, 'DXT5': _t2d.decode_bc3, 'DXT3': _t2d.decode_bc3,
          'BC4': getattr(_t2d, 'decode_bc4', None),
          'BC5': getattr(_t2d, 'decode_bc5', None),
          'BC7': getattr(_t2d, 'decode_bc7', None)}.get(fmt)
    if fn is None:
        return None
    bgra = fn(data, w, h)                    # texture2ddecoder 输出 BGRA
    return Image.frombytes('RGBA', (w, h), bgra, 'raw', 'BGRA')


def convert(path, outdir, preview_dir=None, preview_max=512):
    im = decode_top(path)
    if im is None:
        return None
    os.makedirs(outdir, exist_ok=True)
    base = os.path.splitext(os.path.basename(path))[0]
    fp = os.path.join(outdir, base + '.png')
    im.save(fp)
    if preview_dir:
        os.makedirs(preview_dir, exist_ok=True)
        pv = im.copy()
        pv.thumbnail((preview_max, preview_max), Image.LANCZOS)
        pv.save(os.path.join(preview_dir, base + '_preview.png'))
    return fp


if __name__ == '__main__':
    import glob, sys
    if len(sys.argv) > 2 and sys.argv[1] == '--walk':
        # 递归遍历目录，把所有 .dds 转成同目录旁路 textures_png/
        root = sys.argv[2]
        n = ok = 0
        for dp, _, fs in os.walk(root):
            for f in sorted(fs):
                if not f.lower().endswith('.dds'):
                    continue
                n += 1
                src = os.path.join(dp, f)
                rel = os.path.relpath(dp, root)
                out = os.path.join(root, 'textures_png', rel) if rel != '.' \
                    else os.path.join(root, 'textures_png')
                pvw = os.path.join(root, 'textures_preview', rel) if rel != '.' \
                    else os.path.join(root, 'textures_preview')
                try:
                    r = convert(src, out, pvw)
                except Exception as ex:
                    r = None
                    print('   ERR %s: %s' % (f, ex))
                if r:
                    ok += 1
                    print('   %-44s -> %s' % (f, os.path.basename(r)))
                else:
                    i = dds_info(src) or {}
                    print('   FAIL %-40s fmt=%s dxgi=%s' % (f, i.get('fmt'), i.get('dxgi')))
        print('转换 %d/%d' % (ok, n))
        sys.exit(0)
    root = sys.argv[1]
    for f in sorted(glob.glob(os.path.join(root, '*.dds'))):
        i = dds_info(f)
        r = convert(f, os.path.join(root, '..', 'textures_png'))
        print('%-36s %-6s %4dx%-5d -> %s' % (os.path.basename(f), i['fmt'], i['w'], i['h'],
                                             'OK' if r else 'FAIL'))
