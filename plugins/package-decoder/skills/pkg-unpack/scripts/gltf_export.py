# -*- coding: utf-8 -*-
"""NeoX → glTF 2.0 无损导出器

关键：NeoX 的 ORM 贴图排布 **=** glTF 标准排布
  NeoX  : R=Occlusion, G=Roughness, B=Metalness   (starship.hlsl 原文)
  glTF  : metallicRoughnessTexture: G=Roughness, B=Metalness
          occlusionTexture        : R=Occlusion
  → 同一张贴图可同时挂到 metallicRoughnessTexture 与 occlusionTexture，
    零通道重排、零重编码，真正无损。

坐标系：NeoX 左手 (X宽/Y高/Z长) → glTF 右手 (Y-up, -Z 前)
  变换矩阵 = diag(-1, 1, 1) 作用在 X 上（等价于绕 Y 轴 180°，行列式 +1，保持绕向）
"""
import os, io, json, struct, base64
import numpy as np

import neox_asset as NX


# ============================================================ 容器
class GlbWriter:
    """按 glTF 2.0 规范组装 GLB"""

    def __init__(self, generator="neox-studio"):
        self.generator = generator
        self.bin = bytearray()
        self.bufferViews = []
        self.accessors = []
        self.meshes = []
        self.nodes = []
        self.materials = []
        self.textures = []
        self.images = []
        self.samplers = []
        self.skins = []
        self.animations = []
        self._sampler_cache = {}

    # ---------- 低层 ----------
    def _align4(self):
        while len(self.bin) % 4:
            self.bin.append(0)

    def add_buffer_view(self, data, target=None, byte_stride=None):
        self._align4()
        off = len(self.bin)
        self.bin.extend(data)
        bv = {"buffer": 0, "byteOffset": off, "byteLength": len(data)}
        if target is not None:
            bv["target"] = target
        if byte_stride:
            bv["byteStride"] = byte_stride
        self.bufferViews.append(bv)
        return len(self.bufferViews) - 1

    def add_accessor(self, arr, comp_type, type_str, target=None,
                     minmax=False, normalized=False):
        dtype = {5120: np.int8, 5121: np.uint8, 5122: np.int16, 5123: np.uint16,
                 5125: np.uint32, 5126: np.float32}[comp_type]
        a = np.ascontiguousarray(arr.astype(dtype))
        bv = self.add_buffer_view(a.tobytes(), target)
        acc = {"bufferView": bv, "componentType": comp_type,
               "count": int(a.shape[0]) if a.ndim > 1 else int(a.size),
               "type": type_str}
        if normalized:
            acc["normalized"] = True
        if minmax:
            f = a.astype(np.float64)
            acc["min"] = [float(x) for x in f.min(0)]
            acc["max"] = [float(x) for x in f.max(0)]
        self.accessors.append(acc)
        return len(self.accessors) - 1

    # ---------- 贴图 ----------
    def add_image(self, path_or_bytes, name=None, mime=None):
        if isinstance(path_or_bytes, (bytes, bytearray)):
            data = bytes(path_or_bytes)
        else:
            data = open(path_or_bytes, 'rb').read()
        # 统一转成 PNG/JPEG，其它格式（DDS/TGA）需调用方先转换
        if data[:8] == b'\x89PNG\r\n\x1a\n':
            mime = "image/png"
        elif data[:2] == b'\xff\xd8':
            mime = "image/jpeg"
        else:
            raise ValueError("不支持的贴图格式（需 PNG/JPEG）: %s" % name)
        bv = self.add_buffer_view(data)
        img = {"bufferView": bv, "mimeType": mime}
        if name:
            img["name"] = name
        self.images.append(img)
        return len(self.images) - 1

    def add_texture(self, image_index, wrap=10497, filter_mode=9987):
        key = (image_index, wrap, filter_mode)
        if key in self._sampler_cache:
            return self._sampler_cache[key]
        sidx = None
        for i, s in enumerate(self.samplers):
            if s.get("wrapS") == wrap and s.get("magFilter") == filter_mode:
                sidx = i
                break
        if sidx is None:
            self.samplers.append({"wrapS": wrap, "wrapT": wrap,
                                  "magFilter": filter_mode, "minFilter": 9987})
            sidx = len(self.samplers) - 1
        self.textures.append({"sampler": sidx, "source": image_index})
        idx = len(self.textures) - 1
        self._sampler_cache[key] = idx
        return idx

    # ---------- 材质 ----------
    def add_material(self, name, base_color_tex=None, orm_tex=None, normal_tex=None,
                     emissive_tex=None, base_color_factor=(1, 1, 1, 1),
                     metallic=1.0, roughness=1.0, emissive_factor=None,
                     double_sided=False, alpha_mode="OPAQUE", alpha_cutoff=None):
        mat = {"name": name, "pbrMetallicRoughness": {}}
        pbr = mat["pbrMetallicRoughness"]
        pbr["baseColorFactor"] = list(base_color_factor)
        pbr["metallicFactor"] = float(metallic)
        pbr["roughnessFactor"] = float(roughness)
        if base_color_tex is not None:
            pbr["baseColorTexture"] = {"index": base_color_tex, "texCoord": 0}
        if orm_tex is not None:
            # glTF：G=粗糙 B=金属 —— 与 NeoX ORM 一致，直接复用
            pbr["metallicRoughnessTexture"] = {"index": orm_tex, "texCoord": 0}
            # 同一张图同时作为 AO（R 通道）
            mat["occlusionTexture"] = {"index": orm_tex, "texCoord": 0, "strength": 1.0}
        if normal_tex is not None:
            mat["normalTexture"] = {"index": normal_tex, "texCoord": 0}
        if emissive_tex is not None:
            mat["emissiveTexture"] = {"index": emissive_tex, "texCoord": 0}
        if emissive_factor is None:
            emissive_factor = (1, 1, 1) if emissive_tex is not None else (0, 0, 0)
        mat["emissiveFactor"] = list(emissive_factor)
        mat["doubleSided"] = bool(double_sided)
        if alpha_mode != "OPAQUE":
            mat["alphaMode"] = alpha_mode
            if alpha_cutoff is not None:
                mat["alphaCutoff"] = float(alpha_cutoff)
        self.materials.append(mat)
        return len(self.materials) - 1

    # ---------- 网格 ----------
    def add_mesh(self, name, primitives):
        """primitives: [{'POSITION':acc, 'NORMAL':acc, ..., 'indices':acc, 'material':i}]"""
        self.meshes.append({"name": name, "primitives": primitives})
        return len(self.meshes) - 1

    def add_node(self, name=None, mesh=None, children=None, matrix=None,
                 translation=None, rotation=None, scale=None, skin=None):
        n = {}
        if name:
            n["name"] = name
        if mesh is not None:
            n["mesh"] = mesh
        if children:
            n["children"] = list(children)
        if skin is not None:
            n["skin"] = skin
        if matrix is not None:
            n["matrix"] = [float(x) for x in matrix]
        else:
            if translation is not None:
                n["translation"] = [float(x) for x in translation]
            if rotation is not None:
                n["rotation"] = [float(x) for x in rotation]
            if scale is not None:
                n["scale"] = [float(x) for x in scale]
        self.nodes.append(n)
        return len(self.nodes) - 1

    # ---------- 蒙皮 ----------
    def add_skin(self, joints, ibm_accessor, skeleton=None, name=None):
        s = {"joints": [int(j) for j in joints],
             "inverseBindMatrices": int(ibm_accessor)}
        if skeleton is not None:
            s["skeleton"] = int(skeleton)
        if name:
            s["name"] = name
        self.skins.append(s)
        return len(self.skins) - 1

    # ---------- 输出 ----------
    def to_glb(self, scene_nodes, scene_name="Scene", extras=None):
        gltf = {
            "asset": {"version": "2.0", "generator": self.generator},
            "scene": 0,
            "scenes": [{"name": scene_name, "nodes": list(scene_nodes)}],
        }
        if self.nodes:      gltf["nodes"] = self.nodes
        if self.meshes:     gltf["meshes"] = self.meshes
        if self.materials:  gltf["materials"] = self.materials
        if self.textures:   gltf["textures"] = self.textures
        if self.images:     gltf["images"] = self.images
        if self.samplers:   gltf["samplers"] = self.samplers
        if self.accessors:  gltf["accessors"] = self.accessors
        if self.bufferViews: gltf["bufferViews"] = self.bufferViews
        if self.skins:      gltf["skins"] = self.skins
        if self.animations: gltf["animations"] = self.animations
        if extras:          gltf["extras"] = extras
        gltf["buffers"] = [{"byteLength": len(self.bin)}]

        # 先算好补齐后的 BIN，buffer.byteLength 必须与之一致
        bn = bytes(self.bin)
        bn += b'\x00' * ((4 - len(bn) % 4) % 4)
        gltf["buffers"] = [{"byteLength": len(bn)}]

        js = json.dumps(gltf, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
        js += b' ' * ((4 - len(js) % 4) % 4)          # JSON chunk 必须用空格补齐

        total = 12 + 8 + len(js) + 8 + len(bn)
        out = io.BytesIO()
        out.write(b'glTF' + struct.pack('<II', 2, total))
        out.write(struct.pack('<I', len(js)) + b'JSON' + js)      # chunk 长度 = JSON 实际字节数
        out.write(struct.pack('<I', len(bn)) + b'BIN\x00' + bn)
        return out.getvalue()


# ============================================================ 工具函数
def unorm16_to_f32(a):
    return a.astype(np.float32) / 65535.0


def snorm16_to_f32(a):
    return a.astype(np.float32) / 32767.0


def nx_to_gltf_pos(p):
    """位置：NeoX(左手, X宽 Y高 Z长/前) → glTF(右手, X宽 Y上 -Z前)

    NeoX +Z 是舰首方向（实测主炮挂点 z=+61.56，舰桥 z=-37.54 在尾部）
    glTF 前方是 -Z
    → 翻转 Z 轴即得：(x, y, -z)

    翻转一个轴会把左手系变右手系（这正是目的），代价是三角形绕向反了，
    所以索引必须同步反转（见 reverse_winding）。
    """
    out = np.empty_like(p, dtype=np.float32)
    out[:, 0] = p[:, 0]
    out[:, 1] = p[:, 1]
    out[:, 2] = -p[:, 2]
    return out


def nx_to_gltf_dir(v):
    return nx_to_gltf_pos(v)


def reverse_winding(idx):
    """因翻转 Z 轴导致绕向反转，交换每面第 0/2 个顶点恢复正面朝向"""
    o = idx.copy()
    o[:, 0] = idx[:, 2]
    o[:, 2] = idx[:, 0]
    return o


# NeoX 行向量约定下的换手矩阵：diag(1, 1, -1, 1)
_HAND = np.diag([1.0, 1.0, -1.0, 1.0])


def neo_bone_world_to_gltf(mats):
    """NeoX 骨骼绑定矩阵 → glTF 坐标系的绑定姿态世界矩阵

    输入：每骨骼 16 个 f32，**行向量约定**（平移在最后一行），且已是绑定姿态的
          世界矩阵（实测 a_gun_h_01：骨骼位置全部落在网格包围盒内，父级链自洽）。
    输出：(n,4,4) 行向量约定矩阵，已换手：M' = C·M·C，C = diag(1,1,-1,1)。
          平移分量随之变为 (x, y, -z)，与顶点变换保持一致。
    """
    M = np.asarray(mats, np.float64).reshape(-1, 4, 4)
    Wm = np.einsum('ij,bjk,kl->bil', _HAND, M, _HAND)
    # 末行规整为 [0,0,0,1]，消除浮点噪声
    Wm[:, 3, :3] = 0.0
    Wm[:, 3, 3] = 1.0
    return Wm


def neo_bone_hierarchy(parents, world):
    """由父级链把绑定姿态世界矩阵拆成局部矩阵

    行向量约定下 world = local · parentWorld，故 local = world · inv(parentWorld)。
    返回 (local, children, roots)，children/roots 为骨骼索引。
    """
    n = len(world)
    local = np.zeros_like(world)
    children = [[] for _ in range(n)]
    roots = []
    for i in range(n):
        pi = int(parents[i]) if i < len(parents) else -1
        if 0 <= pi < n and pi != i:
            local[i] = world[i] @ np.linalg.inv(world[pi])
            children[pi].append(i)
        else:
            local[i] = world[i]
            roots.append(i)
    return local, children, roots


def mat_row_to_gltf_flat(M):
    """行向量约定的 4x4 → glTF 的 16 个数（列主序存储）

    glTF 的 matrix/IBM 用列主序数组。行约定矩阵 M 对应的列约定矩阵是 Mᵀ，
    Mᵀ 按列展开 == M 按行展开，故直接 flatten(order='C') 即可。
    """
    return [float(x) for x in np.asarray(M, np.float64).reshape(4, 4).flatten(order='C')]


def neo_skin_attributes(nm, bone_count):
    """取出可直接写入 glTF 的 JOINTS_0 / WEIGHTS_0

    - 无效槽（权重 0 或索引越界）清零
    - 全无效的行（理论上不该有）挂到第 0 根骨骼、权重 1，避免顶点塌到原点
    """
    ji = nm.skin_joints()
    jw = nm.skin_weights()
    valid = (jw > 0) & (ji < bone_count)
    J = np.where(valid, ji, 0).astype(np.uint8)
    Wt = np.where(valid, jw, 0.0).astype(np.float32)
    dead = Wt.sum(1) <= 1e-6
    if dead.any():
        J[dead] = 0
        Wt[dead] = np.array([1.0, 0.0, 0.0, 0.0], np.float32)
    return J, Wt, int(dead.sum())


def compute_tangents(pos, nrm, uv, idx):
    """没有引擎切线时按 MikkTSpace 近似计算（仅在原始缺失时使用）"""
    nv = len(pos)
    tan = np.zeros((nv, 3), np.float32)
    bit = np.zeros((nv, 3), np.float32)
    t = pos[idx]
    u = uv[idx]
    e1 = t[:, 1] - t[:, 0]
    e2 = t[:, 2] - t[:, 0]
    d1 = u[:, 1] - u[:, 0]
    d2 = u[:, 2] - u[:, 0]
    r = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    r = np.where(np.abs(r) < 1e-12, 1e-12, r)
    f = 1.0 / r
    for i in range(3):
        v = f[:, None] * (d2[:, 1:2] * e1 - d1[:, 1:2] * e2)
        np.add.at(tan, idx[:, i], v)
    # 格拉姆-施密特正交化
    n = nrm
    dp = np.einsum('ij,ij->i', tan, n)
    tan = tan - n * dp[:, None]
    ln = np.linalg.norm(tan, axis=1, keepdims=True)
    tan = np.divide(tan, np.maximum(ln, 1e-9))
    return tan
