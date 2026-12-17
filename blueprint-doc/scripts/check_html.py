#!/usr/bin/env python3
"""技术蓝图 HTML 文档的结构校验。

检查项（命中任何一条都算失败）:
- 标签没有闭合或闭合错位；
- <code> 里出现了 <span> 以外的标签（多半是伪代码里的 < 没有转义，例如 List<int>）；
- id 重复（含 SVG 里的 marker id）；
- h2 / h3 没有 id（目录生成不了）；
- 引用了外部资源（外链脚本、样式、图片、字体、iframe，或 href 指向 http 链接）；
- 残留待写标记、Claude 在线文档的专用属性；
- 图（figure.diagram）里没有带 viewBox 的 svg。

用法:
    python check_html.py <文档.html | 文档文件夹>...
退出码: 0 全部通过 / 1 有问题 / 2 用法错误
"""

import re
import sys
from html.parser import HTMLParser
from pathlib import Path

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}
EXTERNAL = re.compile(r"""(?:src|href)\s*=\s*["']?\s*(?:https?:)?//|url\(\s*["']?(?:https?:)?//|@import""", re.I)
LEFTOVER = re.compile(r"待写：|data-claude|data-atom=|data-embed=|data-ref=")


class Checker(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.problems, self.ids = [], [], {}
        self.in_code = 0
        self.fig_depth = None
        self.fig_has_svg = False

    def where(self):
        return f"第 {self.getpos()[0]} 行"

    def handle_starttag(self, tag, attrs):
        self._open(tag, attrs, void=tag in VOID)

    def handle_startendtag(self, tag, attrs):
        self._open(tag, attrs, void=True)

    def _open(self, tag, attrs, void):
        a = dict(attrs)
        if self.in_code and tag != "span":
            self.problems.append(f"{self.where()}: <code> 里出现 <{tag}>，伪代码里的 < 可能没转义成 &lt;")
        if "id" in a:
            if a["id"] in self.ids:
                self.problems.append(f"{self.where()}: id 重复 \"{a['id']}\"（首次在第 {self.ids[a['id']]} 行）")
            else:
                self.ids[a["id"]] = self.getpos()[0]
        if tag in ("h2", "h3") and not a.get("id"):
            self.problems.append(f"{self.where()}: <{tag}> 没有 id，目录里不会出现")
        if tag == "figure" and "diagram" in (a.get("class") or "").split():
            self.fig_depth, self.fig_has_svg = len(self.stack), False
        if tag == "svg" and self.fig_depth is not None:
            if a.get("viewbox") or a.get("viewBox"):
                self.fig_has_svg = True
        if tag == "code":
            self.in_code += 1
        if not void:
            self.stack.append((tag, self.getpos()[0]))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack:
            self.problems.append(f"{self.where()}: 多余的 </{tag}>")
            return
        if self.stack[-1][0] != tag:
            opened = [t for t, _ in self.stack]
            if tag in opened:
                while self.stack and self.stack[-1][0] != tag:
                    t, line = self.stack.pop()
                    self.problems.append(f"第 {line} 行: <{t}> 没有闭合（在 {self.where()} 的 </{tag}> 处发现）")
            else:
                self.problems.append(f"{self.where()}: </{tag}> 找不到对应的开始标签")
                return
        self.stack.pop()
        if tag == "code":
            self.in_code -= 1
        if tag == "figure" and self.fig_depth is not None and len(self.stack) == self.fig_depth:
            if not self.fig_has_svg:
                self.problems.append(f"{self.where()}: figure.diagram 里没有带 viewBox 的 svg")
            self.fig_depth = None


def check(path):
    text = path.read_text(encoding="utf-8")
    c = Checker()
    c.feed(text)
    c.close()
    problems = list(c.problems)
    problems += [f"第 {line} 行: <{t}> 没有闭合" for t, line in c.stack if t not in ("html", "body", "head")]
    for no, line in enumerate(text.splitlines(), 1):
        if EXTERNAL.search(line):
            problems.append(f"第 {no} 行: 引用了外部资源: {line.strip()[:90]}")
        if LEFTOVER.search(line):
            problems.append(f"第 {no} 行: 残留待写标记或在线文档专用属性: {line.strip()[:90]}")
    if not re.search(r"<title>[^<{]+</title>", text):
        problems.append("<title> 为空或还是模板占位")
    return problems


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    files = []
    for arg in sys.argv[1:]:
        p = Path(arg)
        files += sorted(p.rglob("*.html")) if p.is_dir() else [p]
    failed = 0
    for f in files:
        problems = check(f)
        print(f"{'通过' if not problems else '问题 ' + str(len(problems)) + ' 处'}  {f}")
        for p in problems[:30]:
            print(f"    {p}")
        failed += bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
