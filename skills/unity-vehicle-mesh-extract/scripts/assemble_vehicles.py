# -*- coding: utf-8 -*-
r"""载具组装器 —— 把散件网格按 Unity Transform 层级组装成完整模型

背景:
  初版导出的 OBJ 只有网格顶点，未应用 Transform，所有部件堆在原点。

去重策略（实测规律）:
  每个载具通常存在两个副本根:
    <X>_Visual      视觉资源本体（Hull 在原点，无挂载偏移）  <- 优先
    <X>_Fighter     游戏逻辑预制体（带位置补偿）             <- 次选
    <X>_Helicopter / <X>_Bomber / <X>_Projectile / <X>_Pylon
  两者 mesh 覆盖相同，属纯副本，只取一组。

输出 (D:\xdjz\model_assembled\):
  <Kind>\<Country>\<Model>\<Model>.glb   保留部件层级（可分别动炮塔/气动面）
  <Kind>\<Country>\<Model>\<Model>.obj   合并单文件（世界坐标）
  <Kind>\<Country>\<Model>\_parts.tsv    部件清单：name / verts / tris / worldpos
"""
import os, io, re, sys, json, time, pickle, argparse, collections
from io import StringIO

import numpy as np

sys.path.insert(0, r"D:\xdjz")
from _assemble_core import (WorldMatrixSolver, build_mesh_owner, apply_matrix,
                            apply_chirality, apply_normals, needs_face_flip)

import UnityPy
from UnityPy.export.MeshExporter import export_mesh_obj

UNITY3D = r"D:\xdjz\_work\data.unity3d"
TFMPKL = r"D:\xdjz\_transforms.pkl"
VEHJSON = r"D:\xdjz\_vehicles_v3.json"
PATHPKL = r"D:\xdjz\_mesh_paths.pkl"
OUTROOT = r"D:\xdjz\model_assembled"
MATERIALS_PKL = r"D:\xdjz\_materials.pkl"
TEX_CACHE = r"D:\xdjz\_tex_cache"

# ★ 材质槽 -> 用途后缀（实测游戏用的是自定义 Standard 变体，
#   自发光槽叫 _EmissiveTex 而非 Unity 默认的 _EmissionMap）
TEX_SLOT_MAP = {
    '_MainTex': 'A',            # Albedo / BaseColor
    '_BumpMap': 'N',            # Normal (OpenGL, B 通道≈1 -> 直通 glTF)
    '_MetallicGlossMap': 'MGC',  # R=Metallic  G=Gloss(Smoothness)
    '_EmissiveTex': 'EM',
    '_AmbientOcclusion': 'AO',
}
# MGC 是 Unity 风格打包，glTF 的 metallicRoughness 要求 G=Roughness、B=Metallic，
# 因此必须重打包：G' = 255 - Gloss，B' = R(Metallic)。
TEX_LOAD_SLOTS = ('A', 'N', 'MGC', 'EM')

# 场景噪声根名（不是载具部件）
NOISE_ROOT = re.compile(
    r'^(?:angle|WaterGeometry|StonePeaks|Nordic_|Island_|Sandstone_|Viking|Coral_'
    r'|pier_|rocky_|CLS_|.*_testdrive)$', re.I)

# ★ LOD 标记（路径中任何一段命中；取最大序号，>0 即剔除）
#   实测：每个载具的根下挂着 <X>_Hull_LOD0 / _LOD1 / _LOD2 三套子树，
#   若不剔除会得到 3 倍顶点 + 重叠几何。
LOD_RX = re.compile(r'LOD\s*(\d+)', re.I)

# ★ 效果壳 / 水面 / 描边（GO 名或网格名命中即剔除）
EFFECT_RX = re.compile(
    r'^(?:OutlineEffectMesh|water(?:_.*)?|CapturePoint|ReflectionLamps|SmokeTrail|JetFlame'
    r'|Collision(?:_.*)?|.*_Baked.*|.*_physics|.*_Flare.*|.*_Glow.*)$', re.I)

# ★ 皮肤变体蒙皮网格前缀：GO 名以 Skin_ 开头的是皮肤系统覆盖层，
#   与 MeshFilter 主网格几何重复（如 Skin_Type055_LOD0 覆盖 Type055_LOD0 的下半船体）。
#   注意：其余 SkinnedMeshRenderer（螺旋桨 / 发动机 / 护罩 / 炮管）必须保留。
SKIN_GO_PREFIX = 'Skin_'

# 武器导弹（不组装为载具本体）
# ★ 注意：不要用 $ 锚定末尾 —— 实测 `^AGM$` 匹配不上 `AGM-086`，导致 31 个导弹
#   漏进载具队列（AGM-086 / R-73 / FAB3000UMPK / Rim-162 / Hyunmoo3C / Type90SSM1B …）。
WEAPON_RX = re.compile(
    r'^(?:AGM|AIM|R-?\d|Kh|X-?\d|GBU|FAB|KAB|Fab\d|Mark-?\d|Marte|MANSUP|Hyunmoo|HOSBO'
    r'|IRISTFCAAM|Ikara|KEPD|KGGB|LARK|Mace|Paveway|Pike|Pralay|Rim-?\d|SAAW'
    r'|SAM\d|SM-?\d|Shtil|Splinter|TS\d|Type1[27]|Type90|Waverider|X3[18]|X41'
    r'|Zuni|D21|C5NAR|CM-?\d|FEANIX|EMP|FT-9|BA-?\d|AR-\d|Akeron'
    r'|PL\d+|P-\d+|SR-\d+|PSM\d+|Varunastra|Hellspike|UPCMFab|ASR-launcher)', re.I)

# ⛔ 不要用「载具名前缀」规则过滤挂载武器 —— 实测 `Hovercraft_DX125_WZ11W_Helicopter`
#    里的 WZ11W 是 DX125 搭载的**真直升机**（不是武器），一旦按前缀 Hovercraft_ 过滤就被误删。
#    名称侧的 WEAPON_RX（已去掉 $ 锚定）足以覆盖全部 31 个漏网导弹，无需根名规则。
# MountedWeapon_ROOT_RX = re.compile(
#     r'^(?:Aircraft|Drone|Bomber|StrikeFighter|Helicopter|Fighter|Destroyer|Cruiser'
#     r'|Battleship|Frigate|Submarine|Carrier)_[^_]+_[^_]+_', re.I)

# ============================================================================
# 战舰识别（第三轮修正）
# ----------------------------------------------------------------------------
# 为什么不能用「型号前缀聚类」：战舰的网格名全是通用词 —— Hull / Hull_details /
# Hatch_01 / Radar_01 / Rotor_01 / Lift_01，前缀聚类法在这里完全失效。
# 唯一可靠的结构信号是「顶层 GO 名（根名）」，实测 data.unity3d 中真正可玩的
# 战舰约 257 艘（初版只导出 64 艘，其中 ares / archer / black-shark 还是误判）。
#
# 判据 A（主力，覆盖 249 艘）：
#   根名不含噪声/副本后缀
#   且 根的网格集合含名为 Hull / Hull_details / Hull_details_simplified 的通用船体网格
#   且 网格数 >= 3
#   且 至少 2 个网格名命中海军结构词
# 判据 B（人工补充）：判据 A 漏掉的真舰（船体网格带前缀，如 Archer_hull_01 / Ohio_LOD0）
# ============================================================================

# 根名后缀黑名单：弹体 / 挂架 / 副本 / 战利品类
# 注意 Tutorial 不加 $ —— 实测存在 NimitzTutorial 这类无下划线的试驾副本
SHIP_ROOT_DENY = re.compile(
    r'_(?:Projectile|Pylon|Visual|Decoration|Warhead|RemoteLauncher|Fighter|Helicopter|Bomber)$'
    r'|Tutorial'
    r'|^(?:AircraftCarrier|Battleship|Destroyer|Frigate|Cruiser|Submarine|Carrier|StrikeFighter)_',
    re.I)

# ★ 场景 / UI 合成体黑名单（第四轮修正）
# 事故记录：UIBattle（游戏 UI 大场景根）的网格集合里有 388 个网格，含 Hull_details 等
# 通用名，被判据 A 误纳，最终写出 2.88 GB 的 OBJ。两道防线：
#   ① 网格数 > 60 —— 实测真舰最多 53 个网格（IFCX260 / Zeus），场景体 85~388
#   ② 网格名命中 >= 3 个场景词 —— UIBattle 含大量 Nordic_/Island_/CLS_/City_ 等
SCENE_MESH_RX = re.compile(
    r'^(?:Abandoned|Beach|City_|CLS_|Invader|Nordic|Island|Mediterrian|Italian_|Coral|pier|rocky'
    r'|seabottom|coast|zone_|Path|Big_Oil|Lighthouse|Miniature|container|Oil_rig|Land_piece'
    r'|Lollipop|stone|rock|tree|bush|mountain|house|church|wall|road|bldg|grass|cliff|reef|sand'
    r'|Tower|building|fence|dock|harbor|reflect)', re.I)
SHIP_MESH_COUNT_MAX = 60
SHIP_SCENE_HITS_MAX = 3

# 根名精确黑名单：舰炮实体（只有 Hull + Gun + Turret 三个网格，不是船）
SHIP_DENY_EXACT = {
    'HJJ30', 'HPJ45B', 'OTOBreda', 'OTOBredaAegis', 'OTOBredaSuperRapid', 'OerlikonHEL',
    'AFT10', 'SeaDefender', 'Archer', 'TW200RemoteLauncher',
}

# 海军结构词（判据 A 的辅助信号）。注意必须含 hull 词根 ——
# 否则只有 Hull/Hull_alpha/Hull_details 四件套的船（如 Amagi / Type058）会被误过滤。
NAVAL_RX = re.compile(
    r'hull|hatch|radar|rotor|lift|catapult|launcher|turret|rudder|antenna|flagpole|bofors|vls'
    r'|missile|fire_director|holder|cover|fan|b515|asr-launcher|gunbarrel|shroud|deck'
    r'|ciws|sam|sonar|propeller|anchor|mast|radome|gun_|cannon|torpedo|water|reflection'
    r'|gun$|turret$', re.I)

HULL_MESH_NAMES = ('hull', 'hull_details', 'hull_details_simplified')

# 判据 B 人工补充（判据 A 漏网的真舰）
SHIP_EXTRA = {
    'Ohio', 'Type039C', 'JangYeong', 'HSU100', 'Project941Bis',
    'S5Class', 'Nautilos', 'Bermuda', 'Type092', 'Seawolf',
}

# 舰名 -> 国家（推断值，依据型号常识 + 武备来源；不确定者归 Unknown）
SHIP_COUNTRY = {
    # ---------------- 中国 ----------------
    'Type003': 'China', 'Type004': 'China', 'Type022': 'China', 'Type039C': 'China',
    'Type051B': 'China', 'Type052C': 'China', 'Type052D': 'China', 'Type052DM': 'China',
    'Type053H': 'China', 'Type053H2G': 'China', 'Type054': 'China', 'Type054B': 'China',
    'Type055': 'China', 'Type055A': 'China', 'Type056': 'China', 'Type058': 'China',
    'Type071': 'China', 'Type075': 'China', 'Type076': 'China', 'Type092': 'China',
    'Type093AG': 'China', 'Type094': 'China', 'Type636': 'China',
    'Type956E': 'China', 'Type956EM': 'China',
    'Chang': 'China', 'ChongQing': 'China', 'Chengying': 'China', 'ChiXiao': 'China',
    'Huaqing': 'China', 'Liren': 'China', 'Nemesis': 'China', 'ShiYan': 'China',
    'D2500': 'China', 'DF21': 'China', 'Tianjin': 'China', 'Shandong': 'China',
    'Project055G': 'China', 'ProjectCCG90': 'China', 'HSU100': 'China',
    'JariUSV': 'China', 'JariUSVAOrca': 'China',
    # ---------------- 美国 ----------------
    'Zumwalt': 'USA', 'ArleighBurke': 'USA', 'Massachusetts': 'USA', 'Monitor': 'USA',
    'Boston': 'USA', 'BenitoJuarez': 'USA', 'Argonas': 'USA', 'IFCX260': 'USA',
    'Battlecruiser2000': 'USA', 'SeaArcher': 'USA', 'NewJersey': 'USA', 'Iowa': 'USA',
    'Missouri': 'USA', 'Montana': 'USA', 'Spruance': 'USA', 'SanAntonio': 'USA',
    'FortWorth': 'USA', 'IndependenceLC2': 'USA', 'GeraldFord': 'USA',
    'EnterpriseCVN80': 'USA', 'Nimitz': 'USA', 'Midway': 'USA', 'AmericaLHA6': 'USA',
    'CaliforniaCGN36': 'USA', 'CGN41Arkansas': 'USA', 'LongBeach': 'USA', 'Shiloh': 'USA',
    'VellaGulf': 'USA', 'CGX21': 'USA', 'DDGX': 'USA', 'DDG993': 'USA', 'Fletcher': 'USA',
    'JackHLucas': 'USA', 'Johnson': 'USA', 'Monsoor': 'USA', 'Gravely': 'USA',
    'TedStevens': 'USA', 'WaspUH': 'USA', 'GhostCommander': 'USA', 'Swordship': 'USA',
    'Hurricane': 'USA', 'Defiant': 'USA', 'Loon': 'USA', 'REDRUM': 'USA',
    'Teton': 'USA', 'BossShipTeton': 'USA', 'OceanAvenger': 'USA', 'RacingTanker': 'USA',
    'UXVCombatant': 'USA', 'Ohio': 'USA', 'Columbia': 'USA', 'Paladin': 'USA',
    'OrcaXLUUV': 'USA', 'BossShipLDM': 'USA', 'BossShipLDMT2': 'USA',
    # ---------------- 日本 ----------------
    'Yamato': 'Japanese', 'YamatoAegis': 'Japanese', 'MusashiAegis': 'Japanese',
    'Ashigara': 'Japanese', 'Amagi': 'Japanese', 'Akizuki': 'Japanese',
    '30DX': 'Japanese', '07X': 'Japanese', 'Kongo': 'Japanese', 'Hyuga': 'Japanese',
    'Izumo': 'Japanese', 'Kurama': 'Japanese', 'Takanami': 'Japanese',
    'DDG179': 'Japanese', 'Mogami': 'Japanese', 'Taigei': 'Japanese',
    'ShiraneAegis': 'Japanese', 'Zuikaku': 'Japanese', 'Hayabusa': 'Japanese',
    'Katori': 'Japanese', 'DDG203': 'Japanese',
    # ---------------- 俄罗斯 ----------------
    'AdmiralBasisty': 'Russian', 'AdmiralChabanenko': 'Russian', 'AdmiralGorshkov': 'Russian',
    'AdmiralGrigorovich': 'Russian', 'AdmiralHarlamov': 'Russian', 'AdmiralIsakov': 'Russian',
    'AdmiralKuznetzov': 'Russian', 'AdmiralNahimov': 'Russian', 'AdmiralPanteleev': 'Russian',
    'AdmiralUshakov': 'Russian', 'Anchar': 'Russian', 'Barrakuda': 'Russian',
    'BartiniA2000': 'Russian', 'Breeze': 'Russian', 'Derzkiy': 'Russian', 'Groznyy': 'Russian',
    'GradSviyajinsk': 'Russian', 'Kerch': 'Russian', 'Kirov': 'Russian',
    'Kronshtadt': 'Russian', 'Kursk': 'Russian', 'Lider': 'Russian', 'M11Shtorm': 'Russian',
    'MARSUEV': 'Russian', 'Moscow': 'Russian', 'Murena300S': 'Russian',
    'Novorossiysk': 'Russian', 'Project1143E': 'Russian', 'Project1165Svarog': 'Russian',
    'Project1239': 'Russian', 'Project12322': 'Russian', 'Project2145': 'Russian',
    'Project2164E': 'Russian', 'Project22350M': 'Russian', 'Project23560E': 'Russian',
    'Project905': 'Russian', 'Project941Bis': 'Russian', 'ProjectSSA': 'Russian',
    'PyotrVelikiy': 'Russian', 'RAMSTORM1': 'Russian', 'RAMSTORM4': 'Russian',
    'Rusich3000': 'Russian', 'S41Tiger': 'Russian', 'Shtorm': 'Russian',
    'Sovetsk': 'Russian', 'SovetskySoyuz': 'Russian', 'Typhoon': 'Russian',
    'Ulyanovsk': 'Russian', 'Vladivostok': 'Russian', 'VladimirAndreev': 'Russian',
    'YaroslavMudryi': 'Russian', 'K239Belgorod': 'Russian', 'Sawtooth': 'Russian',
    # ---------------- 英国 ----------------
    'Hood': 'UK', 'Vanguard': 'UK', 'QueenElizabeth': 'UK', 'Duncan': 'UK',
    'DefenderD36': 'UK', 'Hampshire': 'UK', 'Trent': 'UK', 'Fearless': 'UK',
    'Type26': 'UK', 'HMSType83': 'UK', 'Rodney': 'UK', 'Bermuda': 'UK',
    # ---------------- 法国 ----------------
    'Aquitaine': 'French', 'BlueShark': 'French', 'Forbin': 'French', 'Normandie': 'French',
    'FREMMEVO': 'French', 'JeannedArc': 'French', 'R91CharlesDeGaulle': 'French',
    'Richelieu': 'French', 'Triomphant': 'French', 'SuperAlsace': 'French',
    'PANG': 'French', 'DCNSEvolved': 'French', 'SNLE': 'French',
    # ---------------- 德国 ----------------
    'F123': 'Germany', 'F124': 'Germany', 'F125': 'Germany', 'F126': 'Germany',
    'F127': 'Germany', 'BismarckH41V': 'Germany', 'Tirpitz': 'Germany',
    'AdmiralGrafSpee': 'Germany',
    # ---------------- 意大利 ----------------
    'AlmiranteGrau': 'Italian', 'LuigiDurand': 'Italian', 'CaioDuilio': 'Italian',
    'VittorioVeneto': 'Italian', 'PaoloThaon': 'Italian', 'GiuseppeGaribaldi': 'Italian',
    'Cavour': 'Italian', 'Trieste': 'Italian',
    # ---------------- 韩国 / 朝鲜 ----------------
    'KDXIIIBatchI': 'Korea', 'KDXIIIBatchII': 'Korea', 'JangYeong': 'Korea',
    'ChoeHyon': 'NorthKorea',
    # ---------------- 其他 ----------------
    'Bhumibol': 'Thailand', 'Martadinata331': 'Indonesia', 'Sriwijaya': 'Indonesia',
    'Nilgiri': 'India', 'Visakhapatnam': 'India', 'Chennai': 'India', 'Vikrant': 'India',
    'JoseRizal': 'Philippines', 'Tamandare': 'Brazil', 'BahiaG40': 'Brazil',
    'Istanbul': 'Turkey', 'TF2000': 'Turkey', 'RD09USV': 'Turkey',
    'F110': 'Spain', 'Hobart': 'Australia',
    'Type32': 'China', 'UXVCombatant': 'UK',
    'PortRoyal': 'USA', 'Seawolf': 'USA', 'FFGX': 'USA', 'Zeus': 'USA',
    'Ibuki': 'Japanese', 'Varyag': 'Russian',
    'FFXBatchIII': 'Korea', 'GeobukseonII': 'Korea', 'KDDX': 'Korea', 'KDDXS': 'Korea',
    'Nusantara': 'Indonesia', 'CVX': 'French',
}


def v3(v):
    return (float(v.x), float(v.y), float(v.z))


def q4(q):
    return (float(q.x), float(q.y), float(q.z), float(q.w))


def parse_obj(txt):
    """解析 OBJ 文本 -> (verts Nx3, faces list, uvs, norms)"""
    verts, uvs, norms, faces = [], [], [], []
    for ln in txt.splitlines():
        if ln.startswith('v '):
            p = ln.split()
            verts.append((float(p[1]), float(p[2]), float(p[3])))
        elif ln.startswith('vt '):
            p = ln.split()
            uvs.append((float(p[1]), float(p[2])))
        elif ln.startswith('vn '):
            p = ln.split()
            norms.append((float(p[1]), float(p[2]), float(p[3])))
        elif ln.startswith('f '):
            idx = []
            for tok in ln.split()[1:]:
                a = tok.split('/')[0]
                if a:
                    k = int(a)
                    idx.append(k - 1 if k > 0 else len(verts) + k)
            if len(idx) >= 3:
                for i in range(1, len(idx) - 1):
                    faces.append((idx[0], idx[i], idx[i + 1]))
    A = np.array(verts, dtype=np.float64) if verts else np.zeros((0, 3))
    return A, faces, uvs, norms


# ============================================================================
# 贴图导出与 PBR 材质构造
# ============================================================================
_TEX_OBJ = {}          # tex_id -> UnityPy ObjectReader
_TEX_CACHE = {}        # (tex_id, kind) -> png path 或 None
_RENDERER_MATS = {}    # go_id -> [material_id]
_MAT_SLOTS = {}        # material_id -> {slot: tex_id}
_TEX_NAME = {}
_MAT_BLEND = {}        # material_id -> (mode, src, dst, zwrite, render_queue)
_TEX_ASTAT = {}        # tex_id -> (低于阈值的像素占比, 高于阈值的像素占比)


def mgc_to_mr(img):
    """MGC(Unity 打包) -> glTF metallicRoughness

    Unity 变体:  R = Metallic, G = Gloss(Smoothness)
    glTF 要求:   R = AO(可留白), G = Roughness, B = Metallic
    """
    from PIL import Image
    a = np.asarray(img.convert('RGBA')).astype(np.int16)
    out = np.empty(a.shape[:2] + (3,), dtype=np.uint8)
    out[..., 0] = 255
    out[..., 1] = 255 - a[..., 1]
    out[..., 2] = a[..., 0]
    return Image.fromarray(out, 'RGB')


def tex_png(tex_id, kind='raw'):
    """Texture2D -> PNG（落盘缓存）。kind='mr' 时输出重打包的 metallicRoughness。"""
    if not tex_id:
        return None
    key = (tex_id, kind)
    if key in _TEX_CACHE:
        return _TEX_CACHE[key]
    os.makedirs(TEX_CACHE, exist_ok=True)
    fn = os.path.join(TEX_CACHE, '%d%s.png' % (tex_id, '' if kind == 'raw' else '_' + kind))
    if os.path.exists(fn):
        _TEX_CACHE[key] = fn
        return fn
    obj = _TEX_OBJ.get(tex_id)
    if obj is None:
        _TEX_CACHE[key] = None
        return None
    try:
        img = obj.read().image
        if img is None:
            raise ValueError('image is None')
        if kind == 'mr':
            img = mgc_to_mr(img)
        img.save(fn, compress_level=1)
    except Exception:
        _TEX_CACHE[key] = None
        return None
    _TEX_CACHE[key] = fn
    return fn


def part_tex(gid):
    """取部件的贴图组 {用途后缀: tex_id}（该 GO 的第一个可用材质）"""
    out = {}
    for mat_id in _RENDERER_MATS.get(gid, []):
        for slot, tid in _MAT_SLOTS.get(mat_id, {}).items():
            s = TEX_SLOT_MAP.get(slot)
            if s and s not in out and tid:
                out[s] = tid
    return out


# ---------------------------------------------------------------- 透明/混合

def _is_transparent(b):
    """材质是否声明了透明混合。

    Unity Standard 的不透明态是 _SrcBlend=1(One) / _DstBlend=0(Zero) / _ZWrite=1 / _Mode=0。
    其余组合（SrcAlpha-OneMinusSrcAlpha / ZWrite=0 / _Mode 2(Fade) 3(Transparent)，
    或 RenderQueue >= 3000 的透明队列）都视为透明。
    """
    mode, src, dst, zw, rq = b
    if mode >= 2:
        return True
    if zw == 0:
        return True
    if (src, dst) != (1, 0):
        return True
    if rq >= 3000:
        return True
    return False


def part_blend(gid):
    """部件所用材质的混合状态。任一条声明透明即返回该条，否则返回第一条。"""
    first = None
    for mat_id in _RENDERER_MATS.get(gid, []):
        b = _MAT_BLEND.get(mat_id)
        if b is None:
            continue
        if first is None:
            first = b
        if _is_transparent(b):
            return b
    return first


def tex_alpha_stats(tex_id):
    """贴图 alpha 的 (低于阈值占比, 高于阈值占比)。按 256×256 抽样，成本恒定。"""
    if not tex_id:
        return (0.0, 1.0)
    if tex_id in _TEX_ASTAT:
        return _TEX_ASTAT[tex_id]
    res = (0.0, 1.0)
    fn = tex_png(tex_id, 'raw')
    if fn:
        try:
            from PIL import Image
            im = Image.open(fn)
            if im.mode == 'RGBA':
                a = np.asarray(im.convert('RGBA').resize((256, 256)))[:, :, 3]
                lo = float((a < 200).mean())
                res = (lo, 1.0 - lo)
        except Exception:
            pass
    _TEX_ASTAT[tex_id] = res
    return res


def alpha_mode_for(name, nverts, texs, gid):
    """决定 glTF 材质的 alphaMode：OPAQUE / MASK / BLEND。

    ⚠️ 不要只按贴图 alpha 判透明：本作大量 albedo 带无意义的 alpha=0
    （DXT5/ETC2_RGBA 打包遗留），一刀切会把船体渲成半透明。
    判据优先级：材质混合状态 → AlphaTest 材质 → 卡片型特效平面。
    """
    aid = texs.get('A')
    if not aid:
        return 'OPAQUE'
    lo, hi = tex_alpha_stats(aid)
    b = part_blend(gid)
    mode = b[0] if b else 0
    if mode == 1:                                   # Cutout / AlphaTest
        return 'MASK' if 0.005 < lo < 0.995 else 'OPAQUE'
    if b is not None and _is_transparent(b) and lo > 0.005:
        return 'BLEND'
    # 卡片型特效平面：顶点极少（4~8）且贴图大面积透明
    # 典型：Rotor_Blur 旋翼模糊盘、Lift_01_alpha 升力扇光晕
    if nverts <= 8 and lo > 0.5:
        return 'BLEND'
    return 'OPAQUE'


def make_material(texs, default_label='', alpha_mode='OPAQUE'):
    """构造 trimesh PBRMaterial。无贴图时退回中性金属灰（避免纯白模）。"""
    from PIL import Image
    import trimesh
    kw = {}
    a = tex_png(texs.get('A'), 'raw')
    n = tex_png(texs.get('N'), 'raw')
    m = tex_png(texs.get('MGC'), 'mr')
    e = tex_png(texs.get('EM'), 'raw')
    if a:
        kw['baseColorTexture'] = Image.open(a)
        kw['baseColorFactor'] = [255, 255, 255, 255]
    else:
        # 无 albedo 时给中性灰，不要纯白（白模感）
        kw['baseColorFactor'] = [150, 155, 160, 255]
    if n:
        kw['normalTexture'] = Image.open(n)
    if m:
        kw['metallicRoughnessTexture'] = Image.open(m)
        kw['metallicFactor'] = 1.0
        kw['roughnessFactor'] = 1.0
    else:
        kw['metallicFactor'] = 0.25
        kw['roughnessFactor'] = 0.62
    if e:
        kw['emissiveTexture'] = Image.open(e)
        kw['emissiveFactor'] = [255, 255, 255]
    if alpha_mode == 'BLEND':
        kw['alphaMode'] = 'BLEND'
    elif alpha_mode == 'MASK':
        kw['alphaMode'] = 'MASK'
        kw['alphaCutoff'] = 0.5
    return trimesh.visual.material.PBRMaterial(name=(default_label or 'mat'), **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--model', default=None, help='只处理指定型号')
    ap.add_argument('--limit', type=int, default=0, help='限制处理数量（调试）')
    ap.add_argument('--no-glb', action='store_true')
    ap.add_argument('--no-merged', action='store_true')
    ap.add_argument('--dry', action='store_true', help='只列识别结果，不加载 unity3d')
    ap.add_argument('--audit', action='store_true',
                    help='手性审计：统计 A(直接用W) 与 B(S·W·S) 两方案的差异面')
    ap.add_argument('--chirality', choices=['w', 's'], default='s',
                    help='世界矩阵手性方案：w=直接用 W；s=S·W·S（默认，数学正确）')
    ap.add_argument('--out', default=OUTROOT, help='输出根目录（默认 model_assembled）')
    ap.add_argument('--tex', action='store_true',
                    help='挂 PBR 材质：按渲染器->材质->贴图 真实引用链绑定 A/N/MGC/EM')
    ap.add_argument('--flipv', choices=['0', '1'], default='1',
                    help='UV 的 V 轴翻转：Unity UV 原点在左下，glTF 在左上，默认翻转')
    ap.add_argument('--texdir', default=None,
                    help='预留：把用到的贴图另存到该目录（当前仅内嵌进 GLB）')
    args = ap.parse_args()

    t0 = time.time()
    print("加载 Transform 数据 ...")
    T = pickle.load(open(TFMPKL, 'rb'))
    go_tfm, tfm = T['go_tfm'], T['tfm']
    go_name, mesh_name = T['go_name'], T['mesh_name']
    solver = WorldMatrixSolver(tfm)
    owner = build_mesh_owner(T['go_meshes'])

    tfm2go = {}
    for gid, tid in go_tfm.items():
        tfm2go.setdefault(tid, gid)

    path_cache = {}

    def go_path(gid, maxdepth=30):
        """返回从顶层根到该 GO 的完整名字链（已缓存）"""
        p = path_cache.get(gid)
        if p is not None:
            return p
        parts = []
        tid = go_tfm.get(gid)
        guard = set()
        for _ in range(maxdepth):
            if not tid or tid in guard or tid not in tfm:
                break
            guard.add(tid)
            g = tfm2go.get(tid)
            nm = go_name.get(g, '')
            if nm:
                parts.append(nm)
            tid = tfm[tid][0]
        parts.reverse()
        path_cache[gid] = parts
        return parts

    def go_root(gid):
        p = go_path(gid)
        return p[0] if p else '(root)'

    def lod_ok(chain):
        """路径中最大 LOD 序号 <= 0 才保留"""
        mx = -1
        for seg in chain:
            for m in LOD_RX.finditer(seg):
                v = int(m.group(1))
                if v > mx:
                    mx = v
        return mx <= 0

    def is_effect(chain, mname):
        if mname and EFFECT_RX.match(mname):
            return True
        for seg in chain:
            if EFFECT_RX.match(seg):
                return True
        return False

    def is_skin_overlay(chain):
        return bool(chain) and chain[-1].startswith(SKIN_GO_PREFIX)

    veh = json.load(io.open(VEHJSON, 'r', encoding='utf-8'))
    CATS = {}
    # 从 manifest 读分类（kind/country/model）
    man = io.open(r"D:\xdjz\model\_MANIFEST.tsv", encoding='utf-8', errors='replace').read().splitlines()
    for ln in man[1:]:
        p = ln.split('\t')
        if len(p) >= 3:
            CATS[p[2].lower()] = (p[0], p[1])

    print("载具 %d / 分类表 %d  (%.0fs)" % (len(veh), len(CATS), time.time() - t0))

    # ---- 第一步：载具选组（战机 / 轰炸机 / 直升机 / 无人机）----
    jobs = []          # (name, root, mids, kind, country)
    for name, info in sorted(veh.items()):
        if args.model and name.lower() != args.model.lower():
            continue
        if WEAPON_RX.match(name):
            continue
        mids = info['mesh_ids']
        # 按「完整路径根名」分组（用 Transform 链实时计算，不依赖旧索引）
        groups = collections.defaultdict(set)
        for mid in mids:
            for gid, kind in owner.get(mid, []):
                r = go_root(gid)
                if not r or NOISE_ROOT.match(r):
                    continue
                groups[r].add(mid)
        if not groups:
            continue
        # 选组：优先 *_Visual（模型本体，坐标干净）；若其覆盖明显偏低则选覆盖最大者
        best = max(groups.items(), key=lambda kv: len(kv[1]))
        pick = None
        for r in sorted(groups):
            if re.search(r'(?:^|_)Visual(?:_Decoration)?$', r):
                if len(groups[r]) >= len(best[1]) * 0.9:
                    pick = r
                    break
        if pick is None:
            pick = best[0]
        kind, country = CATS.get(name.lower(), ('Unknown', 'Unknown'))
        jobs.append((name, pick, groups[pick], kind, country))

    veh_roots = {j[1] for j in jobs}

    # ---- 第二步：战舰自动识别（判据 A + 人工补充）----
    root_meshes = collections.defaultdict(set)     # root -> set(网格名)
    root_mids = collections.defaultdict(set)       # root -> set(mesh_id)
    for gid, lst in T['go_meshes'].items():
        r = go_root(gid)
        if not r:
            continue
        for mid, kindx in lst:
            root_meshes[r].add((mesh_name.get(mid, '') or '').strip())
            root_mids[r].add(mid)

    ship_mesh = {}
    n_A = n_B = 0
    for r, ms in root_meshes.items():
        if r in veh_roots or r in ship_mesh:
            continue
        low = [m.lower() for m in ms]
        if r in SHIP_EXTRA:
            ship_mesh[r] = root_mids[r]
            n_B += 1
            continue
        if NOISE_ROOT.match(r) or SHIP_ROOT_DENY.search(r) or r in SHIP_DENY_EXACT:
            continue
        if not any(m in HULL_MESH_NAMES for m in low):
            continue
        if len(ms) < 3 or len(ms) > SHIP_MESH_COUNT_MAX:
            continue
        if sum(1 for m in ms if SCENE_MESH_RX.match(m)) >= SHIP_SCENE_HITS_MAX:
            continue
        if sum(1 for m in ms if NAVAL_RX.search(m)) < 2:
            continue
        ship_mesh[r] = root_mids[r]
        n_A += 1

    print("战舰识别 = %d（判据A %d / 人工补充 %d）  国家已定 %d" % (
        len(ship_mesh), n_A, n_B, sum(1 for r in ship_mesh if r in SHIP_COUNTRY)))

    # ---- 战舰入队 ----
    for root in sorted(ship_mesh):
        if args.model and root.lower() != args.model.lower():
            continue
        jobs.append((root, root, ship_mesh[root], 'Warships',
                     SHIP_COUNTRY.get(root, 'Unknown')))

    print("待组装 = %d  (战机/直升机/无人机/轰炸机 + 战舰 %d)  (%.0fs)" % (
        len(jobs), len(ship_mesh), time.time() - t0))

    # ---- 输出目录去重：不同队列可能落到同一 <Kind>/<Country>/<Name> ----
    # 实测 BlueShark：载具队列的 Remora_Visual（法军水下无人机）与战舰队列的
    # BlueShark 根撞名，后跑的会静默覆盖先跑的。
    # 规则：型号名 == 根名 的任务优先（模型本体胜副本）。
    dedup = {}
    for j in jobs:
        key = (j[3], j[4], j[0])
        if key not in dedup:
            dedup[key] = j
        elif j[1] == j[0] and dedup[key][1] != dedup[key][0]:
            print("  [去重] %s/%s/%s: root=%s 覆盖 root=%s" % (
                key[0], key[1], key[2], j[1], dedup[key][1]))
            dedup[key] = j
        else:
            print("  [去重] %s/%s/%s: 丢弃 root=%s（保留 root=%s）" % (
                key[0], key[1], key[2], j[1], dedup[key][1]))
    if len(dedup) != len(jobs):
        print("目录去重: %d -> %d" % (len(jobs), len(dedup)))
    jobs = list(dedup.values())

    if args.limit:
        jobs = jobs[:args.limit]

    if args.audit:
        Sx = np.diag([-1.0, 1.0, 1.0, 1.0])
        n_tot = n_diff = 0
        root_tot = collections.Counter()
        root_diff = collections.Counter()
        for name, root, mids, kind, country in jobs:
            for mid in mids:
                for g, k in owner.get(mid, []):
                    if go_root(g) != root:
                        continue
                    tid = go_tfm.get(g)
                    if not tid:
                        continue
                    W = solver.get(tid)
                    n_tot += 1
                    root_tot[root] += 1
                    if not np.allclose(W, Sx @ W @ Sx, atol=1e-6):
                        n_diff += 1
                        root_diff[root] += 1
        print("\n--- 手性审计 ---")
        print("部件实例总数 = %d，A/B 方案不同 = %d (%.2f%%)" % (
            n_tot, n_diff, 100.0 * n_diff / max(1, n_tot)))
        aff = [r for r in root_tot if root_diff[r]]
        full = sum(1 for r in root_tot if root_diff[r] == root_tot[r])
        print("有差异的根 = %d / %d" % (len(aff), len(root_tot)))
        print("  * 全部部件都不同（整机纯镜像，对称模型无视觉差异）= %d" % full)
        print("  * 只有部分部件不同（部件会放错位置，有害）= %d" % (len(aff) - full))
        for r in sorted(aff, key=lambda z: -root_diff[z])[:30]:
            print("     %-28s %d/%d" % (r, root_diff[r], root_tot[r]))
        return

    if args.dry:
        print("\n--- 战舰识别结果（%d）---" % len(ship_mesh))
        for r in sorted(ship_mesh):
            print("   %-16s %-12s meshes=%d" % (r, SHIP_COUNTRY.get(r, 'Unknown'), len(root_meshes[r])))
        print("\n--- 载具任务（%d）---" % (len(jobs) - len(ship_mesh)))
        for j in jobs:
            print("   %-16s %-12s %-11s root=%s" % (j[0], j[4], j[3], j[1]))
        return

    # ---- 加载 unity3d 读网格 ----
    print("\n加载 data.unity3d ...")
    env = UnityPy.load(UNITY3D)
    obj_by_id = {}
    for obj in env.objects:
        t = obj.type.name
        if t == 'Mesh':
            obj_by_id[obj.path_id] = obj
        elif t == 'Texture2D' and args.tex:
            _TEX_OBJ[obj.path_id] = obj
    print("Mesh 对象 = %d  Texture2D = %d  (%.0fs)" % (
        len(obj_by_id), len(_TEX_OBJ), time.time() - t0))

    if args.tex:
        if not os.path.exists(MATERIALS_PKL):
            print("!! 缺少 %s，请先跑 _extract_materials.py" % MATERIALS_PKL)
            return
        M = pickle.load(open(MATERIALS_PKL, 'rb'))
        _RENDERER_MATS.update(M['renderer_mats'])
        _MAT_SLOTS.update(M['mat_slots'])
        _TEX_NAME.update(M['tex_name'])
        _MAT_BLEND.update(M.get('mat_blend', {}))
        print("材质索引: renderer=%d  material=%d  tex=%d  blend=%d" % (
            len(_RENDERER_MATS), len(_MAT_SLOTS), len(_TEX_NAME), len(_MAT_BLEND)))

    os.makedirs(args.out, exist_ok=True)
    results = []
    n_drop_lod = n_drop_skin = n_drop_fx = n_fallback = 0
    for i, (name, root, mids, kind, country) in enumerate(jobs, 1):

        # --- 两遍法：先严格过滤；若整件为空，再放宽（只去效果壳）重来 ---
        def collect(strict):
            """strict=True: 去 LOD>0 + Skin_ 覆盖层 + 效果壳；False: 只去效果壳"""
            got = []
            c_lod = c_skin = c_fx = 0
            # ★ 实例级去重：实测 D2500 / JariUSV / RD09USV / SeaArcher 等 USV 资产的
            #   根下挂着两套**同名、同世界变换、不同 GameObject** 的完整层级，
            #   不去重会导致整船几何完全重合（z-fighting）。
            seen_inst = set()
            for mid in sorted(mids):
                occ = owner.get(mid, [])
                mname = (mesh_name.get(mid, '') or ('mesh_%d' % mid)).strip()
                # 只保留属于所选 root 的实例
                sel = []
                for g, k in occ:
                    if go_root(g) != root:
                        continue
                    ch = go_path(g)
                    if is_effect(ch, mname):
                        c_fx += 1
                        continue
                    if strict:
                        if not lod_ok(ch):
                            c_lod += 1
                            continue
                        if is_skin_overlay(ch):
                            c_skin += 1
                            continue
                    sel.append((g, k))
                if not sel:
                    continue
                obj = obj_by_id.get(mid)
                if not obj:
                    continue
                try:
                    mesh = obj.read()
                    txt = export_mesh_obj(mesh)
                    if not txt:
                        continue
                    V, F, UV, NRM = parse_obj(txt)
                    if len(V) == 0 or not F:
                        continue
                except Exception:
                    continue
                # ★ UV / 法线必须与顶点逐条对应（Unity 导出保证 f a/a/a 同索引），
                #   长度不符时宁可弃用通道，也不能错位贴图。
                if len(UV) != len(V):
                    UV = None
                if len(NRM) != len(V):
                    NRM = None
                safe = re.sub(r'[^A-Za-z0-9_.\-]', '_', mname)
                for gid, kindx in sel:
                    tid = go_tfm.get(gid)
                    if not tid:
                        continue
                    Wraw = solver.get(tid)
                    # ★ 手性修正：导出坐标系下的世界矩阵 M = S·W·S
                    W = apply_chirality(Wraw) if args.chirality == 's' else Wraw
                    ik = (mid, Wraw.round(4).tobytes())   # 同网格 + 同世界矩阵 = 重复实例
                    if ik in seen_inst:
                        continue
                    seen_inst.add(ik)
                    got.append((safe, V, F, UV, NRM, W, kindx, gid))
            return got, c_lod, c_skin, c_fx

        parts, d_lod, d_skin, d_fx = collect(True)
        n_drop_lod += d_lod
        n_drop_skin += d_skin
        n_drop_fx += d_fx
        if not parts:
            parts, _, _, _ = collect(False)
            if parts:
                n_fallback += 1
                print("      [回退] %s 无 LOD0 实例，已放宽过滤" % name)
        if not parts:
            print("  [%3d/%3d] %-26s -> 无有效部件" % (i, len(jobs), name))
            continue

        outdir = os.path.join(args.out, kind, country, name)
        os.makedirs(outdir, exist_ok=True)


        # --- 合并 OBJ（带 vt / vn，面写成 a/a/a）---
        lines = ["# %s  (assembled from %d parts, root=%s)" % (name, len(parts), root)]
        voff = 0
        parts_info = []
        for pname, V, F, UV, NRM, W, kindx, gid in parts:
            Wv = apply_matrix(V, W)
            Nt = apply_normals(NRM, W) if NRM is not None else None
            Fl = [(a, c, b) for a, b, c in F] if needs_face_flip(W) else F
            lines.append("o %s" % pname)
            for x, y, z in Wv:
                lines.append("v %.6f %.6f %.6f" % (x, y, z))
            if UV is not None:
                for u, v in UV:
                    lines.append("vt %.6f %.6f" % (u, v))
            if Nt is not None:
                for x, y, z in Nt:
                    lines.append("vn %.6f %.6f %.6f" % (x, y, z))
            if UV is not None and Nt is not None:
                for a, b, c in Fl:
                    lines.append("f %d/%d/%d %d/%d/%d %d/%d/%d" % (
                        a + voff + 1, a + voff + 1, a + voff + 1,
                        b + voff + 1, b + voff + 1, b + voff + 1,
                        c + voff + 1, c + voff + 1, c + voff + 1))
            else:
                for a, b, c in Fl:
                    lines.append("f %d %d %d" % (a + voff + 1, b + voff + 1, c + voff + 1))
            voff += len(Wv)
            ctr = Wv.mean(axis=0)
            parts_info.append((pname, len(Wv), len(F), ctr[0], ctr[1], ctr[2], kindx))

        if not args.no_merged:
            with io.open(os.path.join(outdir, name + '.obj'), 'w', encoding='utf-8') as f:
                f.write("\n".join(lines))

        # --- GLB（部件层级 + UV + PBR 材质）---
        glb_ok = False
        n_uv = sum(1 for p in parts if p[3] is not None)
        n_tex = 0
        n_blend = n_mask = 0
        if not args.no_glb:
            try:
                import trimesh
                scene = trimesh.Scene()
                seen = collections.Counter()
                mat_cache = {}
                for pname, V, F, UV, NRM, W, kindx, gid in parts:
                    Wv = apply_matrix(V, W)
                    Nt = apply_normals(NRM, W) if NRM is not None else None
                    Fl = [(a, c, b) for a, b, c in F] if needs_face_flip(W) else F
                    nm = pname
                    if seen[nm]:
                        nm = '%s_%02d' % (pname, seen[nm] + 1)
                    seen[pname] += 1
                    kw = {}
                    if UV is not None:
                        U2 = np.array(UV, dtype=np.float64)
                        # ★ Unity 的 UV 原点在左下，glTF 在左上，需翻转 V
                        if args.flipv == '1':
                            U2[:, 1] = 1.0 - U2[:, 1]
                        mat = None
                        if args.tex:
                            texs = part_tex(gid)
                            if texs:
                                n_tex += 1
                                amode = alpha_mode_for(pname, len(V), texs, gid)
                                if amode == 'BLEND':
                                    n_blend += 1
                                elif amode == 'MASK':
                                    n_mask += 1
                                mk = (tuple(sorted(texs.items())), amode)
                                mat = mat_cache.get(mk)
                                if mat is None:
                                    mat = make_material(texs, pname, amode)
                                    mat_cache[mk] = mat
                        kw['visual'] = trimesh.visual.TextureVisuals(uv=U2, material=mat)
                    tm = trimesh.Trimesh(vertices=Wv, faces=np.array(Fl, dtype=np.int64),
                                         process=False, **kw)
                    if Nt is not None:
                        tm.vertex_normals = Nt
                    scene.add_geometry(tm, node_name=nm, geom_name=nm)
                scene.export(os.path.join(outdir, name + '.glb'))
                glb_ok = True
            except Exception as e:
                print("      GLB 失败: %s" % str(e)[:90])

        # --- 部件清单 ---
        with io.open(os.path.join(outdir, '_parts.tsv'), 'w', encoding='utf-8') as f:
            f.write("part\tverts\ttris\tcx\tcy\tcz\trenderer\n")
            for r in parts_info:
                f.write("%s\t%d\t%d\t%.4f\t%.4f\t%.4f\t%s\n" % r)

        tv = sum(r[1] for r in parts_info)
        tf_ = sum(r[2] for r in parts_info)
        results.append((kind, country, name, root, len(parts_info), tv, tf_,
                        n_uv, n_tex, n_blend, 'Y' if glb_ok else 'n'))
        print("  [%3d/%3d] %-11s %-12s %-26s parts=%-4d v=%-7d tris=%-7d uv=%-4d tex=%-4d a=%-3d glb=%s" % (
            i, len(jobs), kind, country, name, len(parts_info), tv, tf_, n_uv, n_tex,
            n_blend, 'Y' if glb_ok else 'n'))

    with io.open(os.path.join(args.out, '_ASSEMBLY_MANIFEST.tsv'), 'w', encoding='utf-8') as f:
        f.write("kind\tcountry\tmodel\troot\tparts\tverts\ttris\tuvparts\ttexparts\talphaparts\tglb\n")
        for r in sorted(results):
            f.write("%s\t%s\t%s\t%s\t%d\t%d\t%d\t%d\t%d\t%d\t%s\n" % r)

    print("\n完成: %d 个载具, 耗时 %.1fs" % (len(results), time.time() - t0))
    print("过滤统计: 剔除 LOD>0 实例 %d / 皮肤覆盖层 %d / 效果壳 %d / 触发回退 %d" % (
        n_drop_lod, n_drop_skin, n_drop_fx, n_fallback))
    if args.tex:
        print("贴图: 缓存 %d 张（%s）" % (
            len([1 for v in _TEX_CACHE.values() if v]), TEX_CACHE))


if __name__ == '__main__':
    main()
