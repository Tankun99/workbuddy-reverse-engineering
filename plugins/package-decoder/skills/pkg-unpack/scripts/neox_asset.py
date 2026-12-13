# -*- coding: utf-8 -*-
"""NeoX 资产原生解析库（.mesh / .mtg / .gim）

设计目标：无损读取，不做任何猜测性转换。
- .mesh  全顶点流保留（位置/法线/切线/索引/顶点标志/UV1/UV2）
- .mtg   材质属性表：着色器路径、贴图槽、UV 参数、渲染状态
- .gim   场景图：挂点名称 + 4x4 变换矩阵（行主序）

容器格式（.mtg / .gim 共用）：
  magic 'C1 59 41 0D'
  u32 totalSize
  u32 flags
  u8  count1 + count1 × null-terminated 字符串   (属性名表)
  u8  count2 + count2 × null-terminated 字符串   (枚举名表)
  ... 属性数据流
"""
import struct
import numpy as np
import re

MAGIC_C1 = b'\xc1\x59\x41\x0d'
MESH_MAGIC = 0xBBC88034


# ============================================================ .mesh
class NeoXMesh:
    """NeoX .mesh 解析结果，保留全部顶点流"""

    # 流语义（实测推断 + 与 starship.hlsl 的 TBN 用法互相印证）
    S_POS, S_NRM, S_TAN, S_IDX, S_FLAG, S_UV1, S_UV2 = 0, 1, 2, 3, 4, 8, 9

    def __init__(self, path):
        self.path = path
        self.streams = {}      # sid -> (count, offset, fmt)
        self.raw_streams = {}  # sid -> 原始 np 数组（无损）
        self.node = {}         # 语义化后的节点数据
        self._parse()

    # ---------- 内部 ----------
    @staticmethod
    def _fmt_bytes(t):
        return {0: 4, 1: 1, 2: 2, 3: 4, 4: 2, 5: 2, 6: 1, 7: 2}.get(t)

    @staticmethod
    def _read_streams(d, tpos, skip):
        if tpos >= len(d):
            return None
        ns = d[tpos]
        if not (1 <= ns <= 24):
            return None
        p = tpos + skip
        if p + ns * 12 > len(d):
            return None
        st = {}
        for _ in range(ns):
            sid = d[p]
            fmt = tuple(d[p + 1:p + 4])
            cnt, off = struct.unpack_from('<II', d, p + 4)
            if sid in st:
                return None
            st[sid] = (cnt, off, fmt)
            p += 12
        base = p
        for sid, (cnt, off, fmt) in st.items():
            bw = NeoXMesh._fmt_bytes(fmt[0])
            if cnt == 0 or bw is None:
                return None
            if base + off + cnt * max(1, fmt[1]) * bw > len(d) + 16:
                return None
        if [v[1] for v in st.values()] != sorted(v[1] for v in st.values()):
            return None
        return st, base

    @staticmethod
    def find_streams(d):
        for tpos in range(0x14, min(0x120, len(d))):
            for skip in (4, 1):
                g = NeoXMesh._read_streams(d, tpos, skip)
                if g and NeoXMesh.S_IDX in g[0]:
                    return g
        return None, None

    @staticmethod
    def read_bhalf(d):
        """包围盒半尺寸：特效网格在 0x24，舰船模型在 0x25（0x24 为对齐字节）"""
        cands = []
        for off in (0x24, 0x25, 0x2c, 0x2d):
            if off + 12 > len(d):
                continue
            b = struct.unpack_from('<3f', d, off)
            if not all(np.isfinite(b)):
                continue
            mx = max(abs(x) for x in b)
            if not (1e-6 < mx < 1e6):
                continue
            nz = sum(1 for x in b if abs(x) > 1e-4)
            cands.append((nz, mx, off, np.array(b, np.float32)))
        if not cands:
            return None, None
        cands.sort(key=lambda c: (-c[0], -c[1], c[2]))
        return cands[0][3], cands[0][2]

    def _read_all_streams(self, d, base):
        """把每个流按 fmt 原样读成 numpy 数组（不做归一化，保持无损）"""
        for sid, (cnt, off, fmt) in self.streams.items():
            t, comps, _norm = fmt
            dtype = {1: 'u1', 2: 'i1', 3: 'u4', 4: 'u2', 5: 'i2', 6: 'i1', 7: 'u2'}.get(t)
            if dtype is None:
                continue
            n = cnt * max(1, comps)
            try:
                arr = np.frombuffer(d, dtype='<' + dtype, count=n, offset=base + off)
            except ValueError:
                continue
            self.raw_streams[sid] = arr.reshape(cnt, comps) if comps > 1 else arr

    def _parse(self):
        d = open(self.path, 'rb').read()
        magic, = struct.unpack_from('<I', d, 0)
        if magic != MESH_MAGIC:
            raise ValueError('not a NeoX .mesh (magic=%#x)' % magic)
        self.ver = struct.unpack_from('<HH', d, 4)
        self.bone_exist = struct.unpack_from('<I', d, 8)[0]
        self.bones = None
        self.skin = None
        self.skin_invalid = None
        self.sections = []

        # 两种布局：v5+ 用流表，v4.x/v3.x 用顺序流（含骨骼）
        st, base = self.find_streams(d)
        if st is not None:
            self.layout = 'stream'
            self.nv, self.nf = struct.unpack_from('<II', d, 0x10)
            self.bhalf, self.bhalf_off = self.read_bhalf(d)
            self.streams = st
            self.base = base
            self._read_all_streams(d, base)
        else:
            self.layout = 'sequential'
            self._parse_sequential(d)

    # ---------- v4.x / v3.x 顺序流（带骨骼） ----------
    @staticmethod
    def _try_sections(d, p):
        """在 p 处尝试解析分段表，用 vc/fc 之和 == 随后 vcount/fcount 做校验。

        通过返回 (sections, vcount, fcount, 数据起始偏移)，失败返回 None。
        """
        try:
            q = p
            secs = []
            for _ in range(256):
                f, = struct.unpack_from('<H', d, q)
                if f == 1:
                    q += 2
                    break
                vc, fc = struct.unpack_from('<II', d, q)
                uvL, cl = d[q + 8], d[q + 9]
                q += 10
                if vc == 0 or fc == 0 or uvL > 8 or cl > 8:
                    return None
                secs.append({'vc': vc, 'fc': fc, 'uv': uvL, 'color': cl})
            else:
                return None
            if not secs:
                return None
            vcount, fcount = struct.unpack_from('<II', d, q)
            if (vcount <= 0 or fcount <= 0
                    or vcount != sum(s['vc'] for s in secs)
                    or fcount != sum(s['fc'] for s in secs)):
                return None
            return secs, vcount, fcount, q + 8
        except Exception:
            return None

    def _parse_sequential(self, d):
        """v4.x/v3.x 布局：骨骼 → 分段 → 位置/法线/切线 → 索引 → UV → 蒙皮

        实测结构（b_missile_xh_01 / s_pioneership_001）：
          0x08 u32 bone_exist
          [bones]  u16 父级链 → 32B 骨骼名 ×n → u8 extra → [28B×n] → 16×f32 绑定矩阵 ×n
          u8 flag, u32 offset
          [sections] 每段 u32 vc + u32 fc + u8 uvLayers + u8 colorLayers
          u32 vcount, u32 fcount
          f32×3×vcount 位置
          f32×3×vcount 法线
          u16 midflag [, f32×3×vcount 切线]
          u16×3×fcount 索引
          每段 UV（uvLayers 层，各 f32×2×vc）+ 顶点色（colorLayers 层）
          u8×4×vcount 骨骼索引 + f32×4×vcount 权重
        """
        p = 0x0C
        if self.bone_exist:
            if self.bone_exist > 1:
                cnt = d[p]; p += 1
                p += 2 + cnt * 4
            bone_count, = struct.unpack_from('<H', d, p); p += 2
            parents = []
            # v4.x 父级索引是 u16；v3.x 是 u8（实测 s_pioneership_001 vs _lod1）
            pf = '<H' if self.ver[0] >= 4 else '<B'
            pstep = 2 if self.ver[0] >= 4 else 1
            for _ in range(bone_count):
                par, = struct.unpack_from(pf, d, p); p += pstep
                parents.append(-1 if par in (0xFFFF, 0xFF) else par)
            names = []
            for _ in range(bone_count):
                raw = d[p:p + 32].split(b'\x00')[0]
                names.append(raw.decode('utf-8', 'replace')); p += 32
            extra = d[p]; p += 1
            if extra:
                p += 28 * bone_count
            mats = []
            for _ in range(bone_count):
                mats.append(struct.unpack_from('<16f', d, p)); p += 64
            self.bones = {'names': names, 'parents': parents, 'mats': mats}

        # 定位分段表：bone_exist=1 时骨骼区后是 [u8 flag][u32 offset]；
        # bone_exist=0 时直接是 [u32 offset]。两者差 1 字节，故用
        # 「各段 vc/fc 之和 == 随后的 vcount/fcount」做校验来挑正确偏移。
        base = p
        cands = ([base + 5, base + 4, base + 1, base] if self.bone_exist
                 else [base + 4, base + 5, base])
        parsed = None
        for cp in cands:
            r = self._try_sections(d, cp)
            if r:
                parsed = r
                break
        if parsed is None:
            raise ValueError('无法定位分段表 (v%d.%d bone_exist=%d @%#x)'
                             % (self.ver[0], self.ver[1], self.bone_exist, base))
        sections, vcount, fcount, p = parsed
        self.sections = sections
        self.nv, self.nf = vcount, fcount

        pos = np.frombuffer(d, dtype='<f4', count=vcount * 3, offset=p).reshape(-1, 3).copy()
        p += 12 * vcount
        nrm = np.frombuffer(d, dtype='<f4', count=vcount * 3, offset=p).reshape(-1, 3).copy()
        p += 12 * vcount
        mid, = struct.unpack_from('<H', d, p); p += 2
        tan = None
        if mid:
            tan = np.frombuffer(d, dtype='<f4', count=vcount * 3, offset=p).reshape(-1, 3).copy()
            p += 12 * vcount
        idx = np.frombuffer(d, dtype='<u2', count=fcount * 3, offset=p).reshape(-1, 3).copy()
        p += 6 * fcount

        # 分段 UV：按顺序拼接成顶点级
        # section = (顶点数 vc, 面数 fc, UV 层数 uvL, 顶点色层数 cl)
        uv_full = np.zeros((vcount, 2), np.float32)
        uv2_full = np.zeros((vcount, 2), np.float32)
        have_uv2 = False
        base_i = 0
        for s in sections:
            vc = s['vc']            # 顶点数
            uvL = s['uv']           # UV 层数
            cl = s['color']         # 顶点色层数
            take = min(vc, max(0, vcount - base_i))
            if uvL > 0:
                u = np.frombuffer(d, dtype='<f4', count=vc * 2, offset=p).reshape(-1, 2)
                p += 8 * vc
                if take:
                    uv_full[base_i:base_i + take] = u[:take]
                if uvL > 1:
                    u2 = np.frombuffer(d, dtype='<f4', count=vc * 2, offset=p).reshape(-1, 2)
                    if take:
                        uv2_full[base_i:base_i + take] = u2[:take]
                    have_uv2 = True
                    p += 8 * vc * (uvL - 1)
            p += 4 * cl * vc
            base_i += vc

        skin = None
        if self.bone_exist:
            # 骨骼索引宽度随版本：v4.x 用 u16，v3.x 用 u8（与父级索引一致）
            if self.ver[0] >= 4:
                ji = np.frombuffer(d, dtype='<u2', count=vcount * 4, offset=p).reshape(-1, 4).copy()
                p += 8 * vcount
                invalid = 0xFFFF
            else:
                ji = np.frombuffer(d, dtype=np.uint8, count=vcount * 4, offset=p).reshape(-1, 4).copy()
                p += 4 * vcount
                invalid = 0xFF
            jw = np.frombuffer(d, dtype='<f4', count=vcount * 4, offset=p).reshape(-1, 4).copy()
            p += 16 * vcount
            skin = (ji, jw)
            self.skin_invalid = invalid
        self.skin = skin

        # 统一存到 raw_streams，复用语义化接口
        self.streams = {self.S_POS: (vcount, 0, (2, 3, 0)),
                        self.S_NRM: (vcount, 0, (2, 3, 0)),
                        self.S_IDX: (fcount * 3, 0, (4, 1, 0))}
        self.raw_streams = {self.S_POS: pos, self.S_NRM: nrm, self.S_IDX: idx.ravel()}
        if tan is not None:
            self.streams[self.S_TAN] = (vcount, 0, (2, 3, 0))
            self.raw_streams[self.S_TAN] = tan
        self.streams[self.S_UV1] = (vcount, 0, (2, 2, 0))
        self.raw_streams[self.S_UV1] = uv_full
        if have_uv2:
            self.streams[self.S_UV2] = (vcount, 0, (2, 2, 0))
            self.raw_streams[self.S_UV2] = uv2_full
        self.bhalf = None
        self.bhalf_off = None
        self.base = 0

    # ---------- 语义化输出 ----------
    def positions(self):
        """世界坐标位置（已按包围盒反归一化）"""
        if self.S_POS not in self.raw_streams:
            return None
        _, _, (t, comps, _n) = self.streams[self.S_POS]
        a = self.raw_streams[self.S_POS].astype(np.float32)
        if t == 2:
            return a
        if t == 5:      # snorm16
            return (a / 32767.0) * (self.bhalf if self.bhalf is not None else 1.0)
        if t == 4:      # unorm16 → ±half
            return ((a / 65535.0) * 2.0 - 1.0) * (self.bhalf if self.bhalf is not None else 1.0)
        return a

    def normals(self):
        if self.S_NRM not in self.raw_streams:
            return None
        _, _, (t, comps, _n) = self.streams[self.S_NRM]
        a = self.raw_streams[self.S_NRM].astype(np.float32)
        if t == 5:
            a = a / 32767.0
        elif t == 4:
            a = a / 65535.0 * 2.0 - 1.0
        ln = np.linalg.norm(a, axis=1, keepdims=True)
        return np.divide(a, np.maximum(ln, 1e-9))

    def tangents(self):
        """切线（法线贴图必需，之前被丢弃）"""
        if self.S_TAN not in self.raw_streams:
            return None
        _, _, (t, comps, _n) = self.streams[self.S_TAN]
        a = self.raw_streams[self.S_TAN].astype(np.float32)
        if t == 5:
            a = a / 32767.0
        elif t == 4:
            a = a / 65535.0 * 2.0 - 1.0
        return a[:, :3] if a.shape[1] >= 3 else a

    def indices(self):
        if self.S_IDX not in self.raw_streams:
            return None
        _, _, (t, _c, _n) = self.streams[self.S_IDX]
        a = self.raw_streams[self.S_IDX].astype(np.uint32).ravel()
        if a.size % 3:
            a = a[:a.size // 3 * 3]
        return a.reshape(-1, 3)

    def uvs(self):
        """默认 UV：优先 UV1(8)，缺失则用 UV2(9)"""
        for sid in (self.S_UV1, self.S_UV2):
            if sid in self.raw_streams:
                _, _, (t, comps, _n) = self.streams[sid]
                a = self.raw_streams[sid].astype(np.float32)
                if t == 4:
                    a = a / 65535.0
                elif t == 5:
                    a = a / 32767.0
                return a[:, :2]
        return None

    def uv2(self):
        if self.S_UV2 not in self.raw_streams:
            return None
        _, _, (t, comps, _n) = self.streams[self.S_UV2]
        a = self.raw_streams[self.S_UV2].astype(np.float32)
        if t == 4:
            a = a / 65535.0
        elif t == 5:
            a = a / 32767.0
        return a[:, :2]

    def vertex_flags(self):
        return self.raw_streams.get(self.S_FLAG)

    # ---------- 蒙皮 ----------
    def has_skin(self):
        return self.skin is not None and self.bones is not None

    def skin_joints(self):
        """每顶点的 4 个骨骼索引（u16）；无效槽为 65535"""
        return None if self.skin is None else self.skin[0]

    def skin_weights(self):
        """每顶点的 4 个骨骼权重（已归一化到 1.0）"""
        if self.skin is None:
            return None
        w = self.skin[1]
        s = w.sum(1, keepdims=True)
        return np.divide(w, np.maximum(s, 1e-8))

    def bone_names(self):
        return None if self.bones is None else self.bones['names']

    def bone_parents(self):
        return None if self.bones is None else self.bones['parents']

    def bone_matrices(self):
        """绑定矩阵（16 f32，行主序）——用作 glTF 的 inverseBindMatrices"""
        return None if self.bones is None else self.bones['mats']

    def skin_report(self):
        if not self.has_skin():
            return '无蒙皮数据'
        n = len(self.bones['names'])
        ji, jw = self.skin
        valid = (jw > 0) & (ji < n)               # 有效影响槽（权重>0 且索引在范围内）
        s = jw.sum(1)
        ok = float((np.abs(s - 1.0) < 0.01).mean()) * 100
        used = np.unique(ji[valid]) if valid.any() else np.array([], int)
        unskinned = int((~valid.any(1)).sum())
        return '骨骼 %d 个｜权重和=1 的顶点 %.0f%%｜实际用到 %d 根｜未蒙皮顶点 %d' % (
            n, ok, len(used), unskinned)

    def report(self):
        lines = ['%s  v%d.%d  %s布局  nv=%d nf=%d' % (
            self.path.split('\\')[-1], self.ver[0], self.ver[1],
            '顺序流' if self.layout == 'sequential' else '流表', self.nv, self.nf)]
        if self.bhalf is not None:
            lines.append('  包围盒半尺寸 @%#x = %s' % (
                self.bhalf_off, tuple(round(float(x), 3) for x in self.bhalf)))
        if self.layout == 'stream':
            for sid in sorted(self.streams):
                cnt, off, fmt = self.streams[sid]
                name = self.STREAM_NAME.get(sid, '未知%d' % sid)
                nbytes = cnt * max(1, fmt[1]) * (self._fmt_bytes(fmt[0]) or 1)
                lines.append('  流%-2d %-8s cnt=%-6d fmt=%s  %d B' % (sid, name, cnt, fmt, nbytes))
        else:
            lines.append('  分段数: %d  合计顶点 %d 面 %d' % (
                len(self.sections), self.nv, self.nf))
            lines.append('  蒙皮: %s' % self.skin_report())
        return '\n'.join(lines)

    STREAM_NAME = {0: '位置', 1: '法线', 2: '切线', 3: '索引', 4: '顶点标志',
                   5: '???5', 6: '???6', 7: '???7', 8: 'UV1', 9: 'UV2'}


# ============================================================ .mtg
class NeoXMtg:
    """NeoX .mtg 材质

    实测结构（c_battlecruiser_l_001.mtg）：
      magic + size + flags
      u8 count1(17) + 属性名表
      u8 count2(16) + 枚举名表
      属性数据流： (id:u8, type:u8, value)
        type 1 = 字符串(null 结尾)
        type 2 = u32
        type 6 = float 数组 (count u32 + floats)
    字符串池里可直接提取：着色器路径、贴图路径、枚举值
    """

    TEXPATH = re.compile(rb'[A-Za-z0-9_/\.]+\.(?:tga|dds|png)\x00')
    SHADERP = re.compile(rb'shader/[A-Za-z0-9_/\.]+\.(?:surf|hlsl|nfx)\x00')
    NAME_RE = re.compile(rb'[A-Za-z0-9_\-/\.]{3,120}\x00')

    def __init__(self, path):
        self.path = path
        self.names1 = []
        self.names2 = []
        self.textures = []      # 贴图路径（保持文件内顺序）
        self.shader = None
        self.enums = []
        self.params = {}        # 名字 -> 值（尽力而为）
        self._parse()

    def _parse(self):
        d = open(self.path, 'rb').read()
        self.size = len(d)
        if d[:4] != MAGIC_C1:
            raise ValueError('not a NeoX asset container')
        self.total = struct.unpack_from('<I', d, 4)[0]
        self.flags = struct.unpack_from('<I', d, 8)[0]

        p = 0x0C
        # --- 表1：属性名 ---
        c1 = d[p]; p += 1
        for _ in range(c1):
            e = d.index(b'\x00', p)
            self.names1.append(d[p:e].decode('utf-8', 'replace'))
            p = e + 1
        # --- 表2：枚举名 ---
        c2 = d[p]; p += 1
        for _ in range(c2):
            e = d.index(b'\x00', p)
            self.names2.append(d[p:e].decode('utf-8', 'replace'))
            p = e + 1
        self.data_start = p

        # --- 字符串池扫描（路径与枚举最可靠的来源）---
        body = d[p:]
        seen = set()
        for m in self.TEXPATH.finditer(body):
            s = m.group()[:-1].decode('utf-8', 'replace')
            if s not in seen:
                seen.add(s)
                self.textures.append(s)
        ms = self.SHADERP.search(body)
        if ms:
            self.shader = ms.group()[:-1].decode('utf-8', 'replace')

        # 枚举值：在表2名字之后出现的、长度较短的可读串
        for m in self.NAME_RE.finditer(body):
            s = m.group()[:-1].decode('utf-8', 'replace')
            if s in self.names1 or s in self.names2:
                continue
            if '.' in s or '/' in s:
                continue
            if 2 <= len(s) <= 32 and s not in self.enums:
                self.enums.append(s)

        # --- 尽力解析数值参数：紧跟贴图路径的 float 数组 = UV 参数 ---
        for m in self.TEXPATH.finditer(body):
            after = body[m.end():m.end() + 24]
            vals = self._try_floats(after)
            if vals:
                self.params.setdefault(m.group()[:-1].decode('utf-8', 'replace'), vals)

    @staticmethod
    def _try_floats(buf):
        """尝试从 buf 中解析 float 数组：形如 06 <count u32> <floats...>"""
        for i in range(min(8, len(buf) - 5)):
            if buf[i] == 0x06:
                cnt = struct.unpack_from('<I', buf, i + 1)[0]
                if 1 <= cnt <= 8 and i + 5 + cnt * 4 <= len(buf):
                    vals = struct.unpack_from('<%df' % cnt, buf, i + 5)
                    if all(np.isfinite(vals)) and all(abs(v) < 1000 for v in vals):
                        return [round(float(v), 4) for v in vals]
        return None

    # ---------- 语义化 ----------
    def texture_map(self):
        """按文件名后缀把贴图归类到语义槽位

        依据 starship.hlsl 实际引用：
          Diffuse_Texture / Normal_Texture / ORM_Texture / Emissive_Texture
          Detail_Normal_Texture / DirtyMap / Camouflage_Map / *_ID
        """
        slots = {}
        for t in self.textures:
            base = t.rsplit('/', 1)[-1].rsplit('.', 1)[0].lower()
            if base.endswith('_d'):
                slots.setdefault('diffuse', []).append(t)
            elif base.endswith('_n'):
                slots.setdefault('normal', []).append(t)
            elif base.endswith('_m'):
                slots.setdefault('orm', []).append(t)          # R=AO G=粗糙 B=金属
            elif base.endswith('_e'):
                slots.setdefault('emissive', []).append(t)
            elif base.endswith('_id'):
                slots.setdefault('id', []).append(t)
            elif 'skinmask' in base:
                slots.setdefault('skinmask', []).append(t)
            else:
                slots.setdefault('other', []).append(t)
        return slots

    def report(self):
        tm = self.texture_map()
        lines = ['%s  %d B' % (self.path.split('\\')[-1], self.size)]
        lines.append('  着色器: %s' % (self.shader or '(未找到)'))
        lines.append('  属性名(%d): %s' % (len(self.names1), ', '.join(self.names1[:8])) + ' ...')
        lines.append('  枚举名(%d): %s' % (len(self.names2), ', '.join(self.names2[:8])) + ' ...')
        lines.append('  枚举值: %s' % ', '.join(self.enums[:10]))
        for k in ('diffuse', 'normal', 'orm', 'emissive', 'id', 'skinmask', 'other'):
            if k in tm:
                lines.append('  %-9s: %s' % (k, tm[k][0].rsplit('/', 1)[-1]))
        if self.params:
            k, v = next(iter(self.params.items()))
            lines.append('  UV 参数样例: %s -> %s' % (k.rsplit('/', 1)[-1], v))
        return '\n'.join(lines)


# ============================================================ .gim
class NeoXGim:
    """NeoX .gim 场景图：子模型引用 + 挂点矩阵（行主序，平移在最后一行）"""

    def __init__(self, path, ship_name=None):
        self.path = path
        d = open(path, 'rb').read()
        self.size = len(d)
        self.ship = ship_name or path.split('\\')[-1].rsplit('.', 1)[0]
        self.children = []
        self.mounts = {}
        self._parse(d)

    def _parse(self, d):
        # 子模型引用（.gim）
        refs = [m.start() for m in re.finditer(rb'model/[^\x00]+?\.gim', d)]
        # 4x4 矩阵：pattern 06 <count=16> <64 bytes>
        mats = []
        for m in re.finditer(rb'\x06[\x00-\x20]\x00\x00\x00', d):
            cnt, = struct.unpack_from('<I', d, m.start() + 1)
            if cnt == 16 and m.start() + 5 + 64 <= len(d):
                fl = np.frombuffer(d, '<f4', 16, m.start() + 5).copy()
                mats.append((m.start(), fl))
        last = mats[-1][0] if mats else -1
        self.children = [d[o:o + len(d[o:d.index(b'\x00', o)])].decode()
                         for o in refs if o > last]

        # 挂点名 + 对应矩阵
        names = [(m.start(), m.group(1).decode('utf-8', 'replace'))
                 for m in re.finditer(rb'\x10\x01([\x20-\x7e]{2,60})\x00', d[:max(last, 0)])]
        mi = 0
        for noff, nm in names:
            while mi < len(mats) - 1 and mats[mi + 1][0] < noff:
                mi += 1
            if mats and mats[mi][0] < noff:
                self.mounts[nm] = mats[mi][1]

    def mount_position(self, name):
        """挂点位置（NeoX 坐标，行主序矩阵平移在最后一行）"""
        m = self.mounts.get(name)
        return None if m is None else tuple(float(x) for x in m.reshape(4, 4)[3, :3])

    def report(self):
        lines = ['%s  %d B' % (self.path.split('\\')[-1], self.size)]
        lines.append('  子模型引用: %d 个' % len(self.children))
        lines.append('  挂点: %d 个' % len(self.mounts))
        for k in list(self.mounts)[:12]:
            p = self.mount_position(k)
            lines.append('    %-22s (%7.2f, %7.2f, %7.2f)' % (k, p[0], p[1], p[2]))
        return '\n'.join(lines)


if __name__ == '__main__':
    import sys, glob, os
    base = r"E:\t-game\apk\星际猎人\_out\ships\c_battlecruiser_l_001"
    print('=' * 78)
    print('【.mesh】')
    print(NeoXMesh(os.path.join(base, 'c_battlecruiser_l_001.mesh')).report())
    print()
    print('=' * 78)
    print('【.mtg】')
    print(NeoXMtg(os.path.join(base, 'c_battlecruiser_l_001.mtg')).report())
    print()
    print('=' * 78)
    print('【.gim】')
    print(NeoXGim(os.path.join(base, 'c_battlecruiser_l_001.gim'), 'c_battlecruiser_l_001').report())
