# -*- coding: utf-8 -*-
r"""把若干型号渲染成一张带标签的总览contact sheet。"""
import os, sys, glob
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, r'D:\xdjz')
import _render_preview as RP

R = r"D:\xdjz\model_assembled"

# (显示名, 型号名)
PICKS = [
    ("Zumwalt", "Zumwalt"), ("Montana", "Montana"), ("Yamato", "Yamato"),
    ("Type055A", "Type055A"), ("Ashigara", "Ashigara"), ("PortRoyal", "PortRoyal"),
    ("Hood", "Hood"), ("Trieste", "Trieste"), ("GeraldFord", "GeraldFord"),
    ("A-10", "A10"), ("F-22", "F22"), ("Su-57", "SU57"), ("J-20", "J20"),
    ("J-35", "J35"), ("Gripen", "Saab-Gripen-E"), ("SR-72", "SR72"),
    ("AH-64E", "AH-64E"), ("Ka-52M", "KA-52M"), ("Mi-28NM", "MI-28NM"),
    ("CH-53E", "CH53E"), ("Tu-95MS", "TU95MS"), ("B-2", "B2Spirit"),
    ("H-8", "H-8"), ("Akinci", "BayraktarAkinci"), ("WZ-11W", "WZ11W"),
    ("S-70", "S70B"), ("Jueying-8", "Jueying-8"), ("V-247", "V247Vigilant"),
]

COLS = 7
TW, TH = 400, 300
LBL = 22


def find(model):
    hits = glob.glob(os.path.join(R, '*', '*', model, model + '.glb'))
    return hits[0] if hits else None


tiles = []
for label, model in PICKS:
    p = find(model)
    if p is None:
        print("  跳过（未找到）:", model)
        continue
    tmp = os.path.join(r'D:\xdjz\_cs_tmp.png')
    try:
        RP.render(p, tmp, ('iso',), size=(TW, TH), uv_origin='top')
    except Exception as e:
        print("  渲染失败 %s: %s" % (model, str(e)[:60]))
        continue
    im = Image.open(tmp).convert('RGB')
    tile = Image.new('RGB', (TW, TH + LBL), (24, 26, 30))
    tile.paste(im, (0, 0))
    d = ImageDraw.Draw(tile)
    d.text((6, TH + 5), label, fill=(230, 232, 236))
    tiles.append(tile)
    print("  ok:", label)

n = len(tiles)
rows = (n + COLS - 1) // COLS
sheet = Image.new('RGB', (COLS * TW, rows * (TH + LBL)), (24, 26, 30))
for i, t in enumerate(tiles):
    sheet.paste(t, ((i % COLS) * TW, (i // COLS) * (TH + LBL)))
out = r'D:\xdjz\_overview_sheet.png'
sheet.save(out, optimize=True)
print("总览图:", out, sheet.size, "%.2f MB" % (os.path.getsize(out) / 1024 / 1024))
if os.path.exists(r'D:\xdjz\_cs_tmp.png'):
    os.remove(r'D:\xdjz\_cs_tmp.png')
