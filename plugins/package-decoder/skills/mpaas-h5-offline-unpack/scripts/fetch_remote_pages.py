#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取 mPaaS/Alipay 系 App 的运行时 H5 页面（静态包之外的那部分）

用法:
    python fetch_remote_pages.py <url清单.txt> [--dest 输出目录] [--delay 0.35] [--depth 1]

设计要点（都是踩过坑才明白的）:
--------
1. **必须连 JS 一起抓。** mPaaS 业务页几乎全是 SPA 空壳：
       <body><div id="app"></div></body>
   正文全在同名 JS（如 `refundChangeInstructionHK.8d2fce5.js`）里。
   **只抓 HTML 会一无所获**（实测正文提取 0 字符 vs JS 里 499 条规则文本）。

2. **资源文件名带内容 hash**，形如 `本名.<7位hex>.js`。不能靠拼固定名，必须从 HTML 里解析。

3. **迭代发现**：抓回的 JS 里还会引用更多页面 URL。
   本脚本每轮把 JS 中发现的新 URL 加入队列，直到收敛或到达 --depth 上限。

4. **相对路径要按页面 URL 解析**（`urllib.parse.urljoin`）。
   根目录页面（如 `otsbussiness/unicomCardAgreement.html`）的相对链接会解析到
   `otsbussiness/css/...`，与子目录页面的解析结果不同 —— 404 多半是这个原因。

5. 落地路径镜像 URL（含 query 用 `__` 拼接后缀），便于回查。

产出:
    <dest>/<host>/<path…>           页面与资源
    <dest>/_fetch_log.txt           逐条结果
"""
import os
import re
import ssl
import sys
import time
import socket
import argparse
import urllib.request
import urllib.parse
import collections

UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 16_6 like Mac OS X) "
      "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/16.6 Mobile/15E148 Safari/604.1")

ASSET_RE = re.compile(
    r"""(?:src|href|data-src)\s*=\s*["']([^"']+\.(?:js|css|json|png|jpg|jpeg|gif|svg|woff2?|ttf))(?:\?[^"']*)?["']""")
URL_RE = re.compile(r"""https?://[A-Za-z0-9\.\-]+(?:/[A-Za-z0-9_\-\./%\?\=\&\+]*)?\.html[A-Za-z0-9_\-\./%\?\=\&\+\#]*""")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("urllist")
    ap.add_argument("--dest", default="./remote")
    ap.add_argument("--delay", type=float, default=0.35)
    ap.add_argument("--depth", type=int, default=1, help="迭代发现轮数")
    ap.add_argument("--max-assets", type=int, default=800)
    ap.add_argument("--same-host", default="", help="只抓取含该子串的同源资源（默认整个 host）")
    args = ap.parse_args()

    socket.setdefaulttimeout(20)
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    dest = os.path.abspath(args.dest)
    os.makedirs(dest, exist_ok=True)

    def get(url):
        req = urllib.request.Request(url, headers={
            "User-Agent": UA, "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": "https://" + urllib.parse.urlparse(url).netloc + "/"})
        r = urllib.request.urlopen(req, context=ctx)
        return r.status, r.read()

    def save(url, body):
        p = urllib.parse.urlparse(url)
        path = p.path.lstrip("/")
        if p.query:
            path += "__" + re.sub(r"[^A-Za-z0-9_=-]", "_", p.query)[:60]
        fp = os.path.join(dest, p.netloc, path)
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, "wb") as f:
            f.write(body)
        return fp

    log = []
    def w(s=""):
        log.append(str(s))

    queue = [u.strip() for u in open(args.urllist, encoding="utf-8") if u.strip()]
    seen_page = set()
    done_asset = set()
    ok = fail = 0

    for rnd in range(args.depth + 1):
        w("")
        w("========== 第 %d 轮，待抓 %d 页 ==========" % (rnd + 1, len(queue)))
        nxt = []
        for i, url in enumerate(queue, 1):
            if url in seen_page:
                continue
            seen_page.add(url)
            try:
                st, body = get(url)
                save(url, body)
                ok += 1
                w("[%2d/%d] OK %d %8d B %s" % (i, len(queue), st, len(body), url))
                txt = body.decode("utf-8", "replace")

                # 同源静态资源
                host = urllib.parse.urlparse(url).netloc
                for m in ASSET_RE.findall(txt):
                    au = urllib.parse.urljoin(url, m).split("#")[0]
                    if urllib.parse.urlparse(au).netloc != host:
                        continue
                    if args.same_host and args.same_host not in au:
                        continue
                    if au in done_asset or len(done_asset) >= args.max_assets:
                        continue
                    done_asset.add(au)
                    try:
                        time.sleep(args.delay)
                        s2, b2 = get(au)
                        save(au, b2)
                        w("        · %d %8d B %s" % (s2, len(b2), au))
                    except Exception as e:
                        w("        · FAIL %s -> %s" % (au, e))

                # 发现新页面
                for u2 in set(URL_RE.findall(txt)):
                    if u2 not in seen_page:
                        nxt.append(u2)
            except Exception as e:
                fail += 1
                w("[%2d/%d] FAIL %s: %s" % (i, len(queue), type(e).__name__, e))
            time.sleep(args.delay)
        queue = nxt
        if not queue:
            break

    w("")
    w("=" * 90)
    w("页面成功 %d / 失败 %d；同源资源 %d" % (ok, fail, len(done_asset)))
    with open(os.path.join(dest, "_fetch_log.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(log))
    print("OK pages_ok=%d fail=%d assets=%d -> %s" % (ok, fail, len(done_asset), dest))
    print("提醒：正文在 JS 里，下一步对这些 JS 做中文规则文本抽取。")


if __name__ == "__main__":
    main()
