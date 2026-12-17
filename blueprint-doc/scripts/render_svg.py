#!/usr/bin/env python3
"""用无头 Edge 或 Chrome 把图渲染成 PNG，检查实际效果。

用法:
    python render_svg.py <文档.html> [--out <目录>] [--dark]   # 渲染文档里每张 figure.diagram 的内联 SVG
    python render_svg.py <图.svg> [<输出.png>]                 # 渲染单个 SVG 文件

HTML 模式会带上文档自己的 <style>，所以 var(--d-*) 颜色变量按文档主题解析；默认浅色，--dark 渲染深色。
PNG 默认写到系统临时目录（不要混进要上传的文档文件夹），按 2 倍像素渲染，文件名是 <文档名>-图<序号>[-dark].png。
退出码: 0 成功 / 1 渲染失败 / 2 用法或环境错误
"""

import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

BROWSERS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
]


def canvas_size(svg_text):
    head = svg_text[:svg_text.find(">") + 1]
    vb = re.search(r'viewBox="\s*[-\d.]+[\s,]+[-\d.]+[\s,]+([\d.]+)[\s,]+([\d.]+)\s*"', head)
    if vb:
        return int(float(vb.group(1))), int(float(vb.group(2)))
    w = re.search(r'\bwidth="(\d+(?:\.\d+)?)"', head)
    h = re.search(r'\bheight="(\d+(?:\.\d+)?)"', head)
    if w and h:
        return int(float(w.group(1))), int(float(h.group(1)))
    return 760, 480


def shoot(browser, page, png, w, h):
    cmd = [browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=2",
           f"--window-size={w},{h}", f"--screenshot={png}", page.as_uri()]
    subprocess.run(cmd, capture_output=True, timeout=60)
    return png.is_file()


def render_html(browser, doc, out_dir, dark):
    # 先去掉注释：模板头部注释里有图的写法示例，不能当成正文里的图
    text = re.sub(r"<!--[\s\S]*?-->", "", doc.read_text(encoding="utf-8"))
    style = "\n".join(re.findall(r"<style>([\s\S]*?)</style>", text))
    figures = re.findall(r'<figure class="diagram">([\s\S]*?)</figure>', text)
    svgs = [m.group(0) for f in figures for m in [re.search(r"<svg[\s\S]*?</svg>", f)] if m]
    if not svgs:
        print("文档里没有 figure.diagram 图")
        return 0
    theme = "dark" if dark else "light"
    ok = True
    for i, svg in enumerate(svgs, 1):
        w, h = canvas_size(svg)
        page = out_dir / f"_render_{doc.stem}_{i}.html"
        page.write_text(
            f'<!doctype html><html data-theme="{theme}"><head><meta charset="utf-8"><style>{style}</style>'
            f"<style>body{{margin:0;background:var(--bg)}} svg{{display:block;width:{w}px;height:{h}px;"
            f"font-family:var(--sans)}}</style></head><body>{svg}</body></html>", encoding="utf-8")
        png = out_dir / f"{doc.stem}-图{i}{'-dark' if dark else ''}.png"
        png.unlink(missing_ok=True)
        if shoot(browser, page, png, w, h):
            print(f"已渲染 {png}（画布 {w}x{h}）")
        else:
            print(f"第 {i} 张图渲染失败")
            ok = False
        page.unlink(missing_ok=True)
    return 0 if ok else 1


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="把图渲染成 PNG 检查效果")
    ap.add_argument("src")
    ap.add_argument("png", nargs="?")
    ap.add_argument("--out", help="HTML 模式下 PNG 的输出目录，默认系统临时目录")
    ap.add_argument("--dark", action="store_true", help="HTML 模式下按深色主题渲染")
    args = ap.parse_args()

    browser = next((b for b in BROWSERS if Path(b).is_file()), None)
    if not browser:
        print("找不到 Edge 或 Chrome，无法渲染")
        return 2
    src = Path(args.src).resolve()
    if src.suffix.lower() in (".html", ".htm"):
        out_dir = Path(args.out).resolve() if args.out else Path(tempfile.gettempdir()) / "blueprint-doc-render"
        out_dir.mkdir(parents=True, exist_ok=True)
        return render_html(browser, src, out_dir, args.dark)

    png = Path(args.png).resolve() if args.png else src.with_suffix(".png")
    w, h = canvas_size(src.read_text(encoding="utf-8"))
    if not shoot(browser, src, png, w, h):
        print("渲染失败，没有生成 PNG")
        return 1
    print(f"已渲染 {png}（画布 {w}x{h}，2 倍像素）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
