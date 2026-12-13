# -*- coding: utf-8 -*-
r"""载具组装器核心 —— 按 Unity Transform 层级计算世界矩阵

背景:
  初版导出的 OBJ 只有网格顶点，未应用 Transform，所有部件堆在原点。
  本模块读回 Transform 层级，计算每个部件宿主的**世界矩阵**。

数学:
  局部矩阵 L = T(localPosition) @ R(localRotation) @ S(localScale)
  世界矩阵 W = W(father) @ L        (根节点 W = L)
"""
import numpy as np


def quat_to_mat(q):
    """Unity 四元数 (x,y,z,w) -> 3x3 旋转矩阵（与 Matrix4x4.Rotate 一致）"""
    x, y, z, w = q
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return np.array([
        [1 - 2 * (yy + zz), 2 * (xy - wz),     2 * (xz + wy)],
        [2 * (xy + wz),     1 - 2 * (xx + zz), 2 * (yz - wx)],
        [2 * (xz - wy),     2 * (yz + wx),     1 - 2 * (xx + yy)],
    ], dtype=np.float64)


def local_matrix(pos, rot, scale):
    """构造 4x4 局部矩阵 = T @ R @ S"""
    M = np.eye(4, dtype=np.float64)
    M[:3, :3] = quat_to_mat(rot) * np.array(scale, dtype=np.float64)[None, :]
    M[:3, 3] = pos
    return M


class WorldMatrixSolver:
    """带记忆化的世界矩阵求解器（迭代实现，防深链爆栈 + 防循环引用）"""

    def __init__(self, tfm):
        self.tfm = tfm                # {tfm_id: (father, pos, rot, scale)}
        self.cache = {}

    def get(self, tfm_id):
        if tfm_id in self.cache:
            return self.cache[tfm_id]
        if tfm_id not in self.tfm:
            return np.eye(4, dtype=np.float64)

        # 迭代向上收集到根的链
        chain = []
        cur = tfm_id
        guard = set()
        while cur and cur not in self.cache and cur in self.tfm and cur not in guard:
            guard.add(cur)
            chain.append(cur)
            cur = self.tfm[cur][0]
        # 起点矩阵：命中缓存 or 单位阵
        W = self.cache.get(cur, np.eye(4, dtype=np.float64))
        # 自顶向下累乘
        for tid in reversed(chain):
            _, pos, rot, scale = self.tfm[tid]
            W = W @ local_matrix(pos, rot, scale)
            self.cache[tid] = W
        return self.cache[tfm_id]


def build_mesh_owner(go_meshes):
    """反转 go_meshes -> {mesh_id: [(go_id, kind), ...]}

    ★ 必须去重：实测 1042 个 GameObject 在 go_meshes 里被**重复登记**同一
    (mesh_id, kind)（疑似 bundle 依赖重复导出），不去重会导致 D2500 / JariUSV /
    IcarusUSV / RD09USV 等型号出现完全重合的重复部件。
    """
    out = {}
    for gid, lst in go_meshes.items():
        for mid, kind in set(lst):
            out.setdefault(mid, []).append((gid, kind))
    return out


def apply_matrix(verts, M):
    """把 Nx3 顶点按 4x4 矩阵变换"""
    if len(verts) == 0:
        return verts
    v4 = np.concatenate([verts, np.ones((len(verts), 1), dtype=np.float64)], axis=1)
    out = v4 @ M.T
    return out[:, :3]


# ============================================================================
# ★ 手性修正（第五轮，必须）
# ----------------------------------------------------------------------------
# UnityPy 的 export_mesh_obj 会把顶点写成 (-x, y, z)，即
#     p_obj = S @ p_unity,      S = diag(-1, 1, 1)
# 这是左手系(Unity) -> 右手系(OBJ/glTF) 的镜像约定。
#
# 设 Unity 世界变换为 W，Unity 世界坐标 w_unity = W @ p_unity。
# 输出文件里同一个物理点的坐标必须是导出器风格的世界坐标：
#     w_obj = S @ w_unity = S @ W @ p_unity = S @ W @ S @ p_obj
# 故正确的世界矩阵是  M = S @ W @ S  ，而**不是**直接用 W。
#
# 直接用 W 的后果（已由 --audit 实测）：449 个型号中 377 个出现「部分部件位置错误」，
# 全库 9610 个部件实例里 5900 个（61.4%）的变换与正确值不符。
#
# 直觉解释：S@R@S 会把旋转矩阵的第 0 行与第 0 列取反，于是
#   绕 X 轴旋转 -> 不变
#   绕 Y 轴旋转 -> 角度反号
#   绕 Z 轴旋转 -> 角度反号
#   沿 X 平移   -> 符号反转
# 载具的部件大量带转向/俯仰/滚转与偏移，因此差异面非常大。
# ============================================================================
S_CHIRALITY = np.diag([-1.0, 1.0, 1.0, 1.0])


def apply_chirality(W):
    """把 Unity 左手系世界矩阵换算成导出坐标系下的等价矩阵：M = S @ W @ S"""
    return S_CHIRALITY @ W @ S_CHIRALITY


def normal_matrix(M):
    """法线变换矩阵（逆转置）。不可用 M 的旋转部分直接乘法线，否则非等比缩放/错切下朝向错误。"""
    return np.linalg.inv(M[:3, :3]).T


def apply_normals(N, M):
    """变换法线并归一化。N: Nx3"""
    if len(N) == 0:
        return N
    out = N @ normal_matrix(M).T
    n = np.linalg.norm(out, axis=1, keepdims=True)
    n[n < 1e-12] = 1.0
    return out / n


def needs_face_flip(M):
    """det(M3x3) < 0 表示含镜像（负缩放），三角形绕序需翻转以保持法线朝外"""
    return np.linalg.det(M[:3, :3]) < 0
