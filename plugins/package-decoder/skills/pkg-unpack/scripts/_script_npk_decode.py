# -*- coding: utf-8 -*-
"""
script.npk（NeoX NXZ/G86 块）解码器 —— 2026-09-11 逆向自 nxio3.npyd.dll

块结构（16 字节头）:
  0x00 "NXZ\\0"  0x04 "G86\\0"  0x08 u16 压缩类型(4=zstd)  0x0A u16  0x0C u32
载荷 = block[0x10:]:
  [0..3]   u32  解压后大小
  [4..4+128]  RSA(1024, PKCS1) 加密的 4 字节流密码种子（客户端内嵌公钥可解）
  [4+128..]   流密码密文
流密码:  w = u32le(x); w ^= state; state = rol(state,13)*5 + 0xE6546B64
尾部不足 4 字节: out[i] = x[i] ^ byte(state >> 8i)
"""
import struct, base64, io, os

ROOT = r"E:\t-game\apk\星际猎人"

# ---------- RSA 公钥（运行时从 c_common.dll 提取，4096 位） ----------
import re as _re
_DLL_CCOMMON = os.path.join(ROOT, "client", "c_common.dll")

def _extract_pem():
    b = open(_DLL_CCOMMON, "rb").read()
    m = _re.search(rb'-----BEGIN RSA PUBLIC KEY-----.*?-----END RSA PUBLIC KEY-----', b, _re.S)
    return m.group().decode()

def _load_pkcs1_pubkey(pem):
    """解析 PKCS#1 RSAPublicKey ::= SEQUENCE { modulus, publicExponent }"""
    body = b"".join(l.encode() for l in pem.splitlines() if "-----" not in l)
    der = base64.b64decode(body)
    def rd(d, i):
        tag = d[i]; i += 1
        n = d[i]; i += 1
        if n & 0x80:
            k = n & 0x7F; n = int.from_bytes(d[i:i+k], 'big'); i += k
        return tag, d[i:i+n], i + n
    tag, seq, _ = rd(der, 0)
    assert tag == 0x30
    _, n, i = rd(seq, 0)
    _, e, _ = rd(seq, i)
    return int.from_bytes(n, 'big'), int.from_bytes(e, 'big')

_N, _E = _load_pkcs1_pubkey(_extract_pem())
_RSA_LEN = (_N.bit_length() + 7) // 8

def _rsa_public_decrypt(blob):
    """等价 OpenSSL RSA_public_decrypt(..., RSA_PKCS1_PADDING)，返回恢复的明文"""
    m = pow(int.from_bytes(blob, 'big'), _E, _N)
    em = m.to_bytes(_RSA_LEN, 'big')
    if em[0] != 0 or em[1] != 1:
        raise ValueError("bad PKCS1 type-1 header")
    z = em.index(0, 2)
    return em[z + 1:]

def _stream_decrypt(data, seed):
    out = bytearray(len(data))
    st = seed & 0xFFFFFFFF
    n4 = len(data) // 4
    for i in range(n4):
        o = i * 4
        w = int.from_bytes(data[o:o + 4], 'little') ^ st
        out[o:o + 4] = w.to_bytes(4, 'little')
        st = (((st << 13) | (st >> 19)) & 0xFFFFFFFF) * 5 + 0xE6546B64 & 0xFFFFFFFF
    for j in range(len(data) - n4 * 4):
        o = n4 * 4 + j
        out[o] = data[o] ^ ((st >> (8 * j)) & 0xFF)
    return bytes(out)

import zstandard as _zstd
_Z = _zstd.ZstdDecompressor()

def decode_block(block):
    """输入一个 NXZ\\0G86\\0 块，返回解压后的原始文件内容"""
    if block[:8] != b"NXZ\x00G86\x00":
        raise ValueError("not an NXZ block")
    payload = block[0x10:]
    size = struct.unpack_from('<I', payload, 0)[0]
    seed = int.from_bytes(_rsa_public_decrypt(payload[4:4 + _RSA_LEN]), 'little')
    data = payload[4 + _RSA_LEN:]
    plain = _stream_decrypt(data, seed)
    out = _Z.decompress(plain, max_output_size=max(1 << 24, size + 64))
    return out

# ---------- script.npk 索引 ----------
ROOT = r"E:\t-game\apk\星际猎人"
_IDX_OFF = 0x11565DE0
_CNT = 20141

def load_index(path=os.path.join(ROOT, "script.npk")):
    fh = open(path, 'rb')
    fh.seek(_IDX_OFF)
    reg = fh.read()
    ents = []
    for k in range(_CNT):
        a, off, csize, usize, h1, h2, types = struct.unpack_from('<7I', reg, k * 28)
        ents.append(dict(offset=off, csize=csize, usize=usize,
                         hash=(h2 << 32) | h1,
                         dtype=types & 0xFFFF, etype=(types >> 16) & 0xFF))
    return fh, ents

if __name__ == '__main__':
    fh, ents = load_index()
    data = open(os.path.join(ROOT, "script.npk"), 'rb').read()
    ok = fail = 0
    for k in range(5):
        e = ents[k]
        o = e['offset']
        end = ents[k + 1]['offset'] if k + 1 < _CNT else len(data)
        blk = data[o:end]
        try:
            out = decode_block(blk)
            ok += 1
            print("block%-4d off=%-10d 解压 %d 字节  头部=%r" % (k, o, len(out), out[:48]))
        except Exception as ex:
            fail += 1
            print("block%-4d off=%-10d 失败: %s" % (k, o, ex))
    fh.close()
    print("\n成功 %d / 失败 %d" % (ok, fail))
