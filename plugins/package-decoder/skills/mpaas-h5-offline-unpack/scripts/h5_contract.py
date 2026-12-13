#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mPaaS / Alipay 系 H5 离线包的前后端契约抽取器（纯标准库）

用法:
    python h5_contract.py <解包输出目录>

输入：amr_unpack.py 产出的目录，形如
    <root>/<appId>/src/**/*.{js,html,json}

产出 4 张表（按信噪比排序）:
    1. 路由表        hpmfile.json（注意：模板里 launchParams.url 恒为 /www/index.html）
    2. 页面清单      .html —— 页面名本身就是功能名，最高信噪比
    3. RPC 契约      api:"<op>" + method:"get|post" 配对
    4. JSAPI 桥      AlipayJSBridge.call("<name>")
"""
import os
import re
import sys
import json
import collections


def read(p):
    try:
        return open(p, "r", encoding="utf-8", errors="replace").read()
    except Exception:
        return ""


def appdirs(root):
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d)
        if os.path.isdir(p) and re.fullmatch(r"\d+", d):
            yield d, p


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    root = os.path.abspath(sys.argv[1])

    out = []
    def w(s=""):
        out.append(str(s))

    # ---------- 收集 js/html ----------
    files = []
    for appid, p in appdirs(root):
        for dp, _, fs in os.walk(p):
            for fn in fs:
                if fn.endswith((".js", ".html")):
                    files.append((appid, os.path.join(dp, fn)))
    w("# 扫描 %d 个 js/html，来自 %d 个离线包" % (len(files), len(list(appdirs(root)))))
    w("")

    # ---------- 1. 路由表 ----------
    w("#" * 96)
    w("# 1. 路由表 hpmfile.json")
    w("#" * 96)
    for appid, p in appdirs(root):
        f = os.path.join(p, "src", "hpmfile.json")
        if not os.path.isfile(f):
            continue
        try:
            j = json.loads(read(f))
        except Exception as e:
            w("  appId %s 解析失败: %s" % (appid, e))
            continue
        lp = j.get("launchParams", {})
        host = j.get("host", {})
        w("  appId %-12s name=%-10s ver=%-12s launch=%s  online=%s" % (
            appid, j.get("name", ""), j.get("version", ""),
            lp.get("url", ""), host.get("online", "")))
    w("  ⚠ 模板生成的 hpmfile.json 的 launchParams.url 恒为 /www/index.html，不是真实路由。")
    w("")

    # ---------- 2. 页面清单 ----------
    w("#" * 96)
    w("# 2. H5 页面清单（页面名即功能名）")
    w("#" * 96)
    bypkg = collections.defaultdict(list)
    for appid, fp in files:
        if fp.endswith(".html"):
            bypkg[appid].append(os.path.relpath(fp, os.path.join(root, appid, "src")))
    w("总计 %d 个 HTML 页面" % sum(len(v) for v in bypkg.values()))
    for appid in sorted(bypkg):
        w("")
        w("--- appId %s → %d 页 ---" % (appid, len(bypkg[appid])))
        for h in sorted(bypkg[appid]):
            w("   %s" % h)
    w("")

    # ---------- 3. RPC 契约 ----------
    w("#" * 96)
    w('# 3. RPC 契约（统一派发器 api:"<op>"）')
    w("#" * 96)
    # ⚠ 口径说明（真实踩坑）：
    #   只认 api:"..." 是最可靠的口径。
    #   若用宽泛正则 (0,x.y)("...") 抽取，会把 URL 参数取值器一并算进来：
    #       (0,o.getParam)("fromPage")        → fromPage 是 URL 参数，不是接口
    #       (0,A.getParsedParam)("...")       → 同上
    #       (0,C.Watch)("someProp")           → Vue 响应式依赖，不是接口
    #   实测这会让接口数从 65 虚高到 361。必须按调用点函数名过滤。
    api_re = re.compile(r"""api\s*:\s*["']([A-Za-z][A-Za-z0-9_]{2,60})["']""")
    meth_re = re.compile(r"""method\s*:\s*["'](get|post|put|delete)["']""")
    # 真 RPC helper：被压缩成 .default / .rpc / .post / .get / .call / .send 别名
    rpc_re = re.compile(
        r"""\(\s*0\s*,\s*([A-Za-z_$][\w$]*\.(?:default|rpc|post|get|call|send))\s*\)\s*\(\s*["']([A-Za-z][A-Za-z0-9_]{2,60})["']""")
    # 明确排除的取值器（URL / meta / Vue 响应式）
    EXCLUDE = ("getParam", "getUrlParam", "setUrlParam", "getParsedParam",
               "getMetaContent", "Watch", "pushOperationRecord")

    # 宽松口径（仅用于量化"如果不加过滤会虚高多少"，不参与结果）
    loose_re = re.compile(r"""\(\s*0\s*,\s*([A-Za-z_$][\w$]*(?:\.[\w$]+)*)\s*\)\s*\(\s*["']([A-Za-z][A-Za-z0-9_]{2,60})["']""")

    apis = collections.Counter()          # 高置信（api:"..."）
    apis_extra = collections.Counter()    # 中置信（RPC helper 调用点）
    methods = collections.Counter()
    per_pkg = collections.defaultdict(collections.Counter)
    srcmap = collections.defaultdict(set)
    urlparams = set()

    for appid, fp in files:
        t = read(fp)
        for m in api_re.findall(t):
            apis[m] += 1
            per_pkg[appid][m] += 1
            srcmap[m].add(os.path.basename(fp))
        for m in meth_re.findall(t):
            methods[m] += 1
        for fn, m in rpc_re.findall(t):
            if m not in apis:
                apis_extra[m] += 1
                per_pkg[appid][m] += 1
                srcmap[m].add(os.path.basename(fp))
        for fn, m in loose_re.findall(t):
            if any(x in fn for x in EXCLUDE):
                urlparams.add(m)

    w("高置信 api:\"...\" 操作名 : **%d 个**" % len(apis))
    w("中置信 RPC helper 调用点  : **%d 个**" % len(apis_extra))
    w("合计可采信                : **%d 个**" % (len(apis) + len(apis_extra)))
    w("若不按调用点函数名过滤，宽松正则会额外引入 %d 个 URL 参数名（已排除）" % len(urlparams))
    w("HTTP 方法分布: %s" % ", ".join("%s:%d" % (k, v) for k, v in methods.most_common()))
    w("")
    w("%-50s %-7s %6s  %s" % ("操作名", "口径", "命中", "出现文件"))
    w("-" * 116)
    for k, v in apis.most_common():
        w("%-50s %-7s %6d  %s" % (k, "api:", v, ",".join(sorted(srcmap[k])[:3])))
    for k, v in sorted(apis_extra.items(), key=lambda x: -x[1]):
        w("%-50s %-7s %6d  %s" % (k, "helper", v, ",".join(sorted(srcmap[k])[:3])))
    w("")
    if urlparams:
        w("（被判为 URL 参数而排除，不计入接口：%s）" % ", ".join(sorted(urlparams)[:80]))
        w("")
    for appid in sorted(per_pkg):
        w("--- appId %s (%d 个 api) ---" % (appid, len(per_pkg[appid])))
        for k, v in per_pkg[appid].most_common():
            w("   %-52s x%d" % (k, v))
        w("")

    # ---------- 4. JSAPI 桥 ----------
    w("#" * 96)
    w("# 4. H5 ↔ 原生 JSAPI 桥")
    w("#" * 96)
    br_re = re.compile(
        r"""(?:AlipayJSBridge|AlipayJSBridgeScope|my|ap)\s*\.\s*(?:call|ready)\s*\(\s*["']([A-Za-z0-9_.]{3,60})["']""")
    br2 = re.compile(r"""\.call\s*\(\s*["']([a-zA-Z][A-Za-z0-9_]{3,50})["']\s*,""")
    bridges = collections.Counter()
    for appid, fp in files:
        t = read(fp)
        for m in br_re.findall(t):
            bridges[m] += 1
        for m in br2.findall(t):
            bridges[m] += 1
    w("共 %d 个桥方法" % len(bridges))
    for k, v in bridges.most_common():
        w("  %-52s x%d" % (k, v))

    txt = "\n".join(out)
    dst = os.path.join(root, "_contract.txt")
    with open(dst, "w", encoding="utf-8") as f:
        f.write(txt)
    print("可采信 api %d 个（高置信 %d + helper %d，已排除 URL 参数 %d 个）/ 桥方法 %d / 页面 %d" % (
        len(apis) + len(apis_extra), len(apis), len(apis_extra),
        len(urlparams), len(bridges), sum(len(v) for v in bypkg.values())))
    print("完整结果 -> %s" % dst)


if __name__ == "__main__":
    main()
