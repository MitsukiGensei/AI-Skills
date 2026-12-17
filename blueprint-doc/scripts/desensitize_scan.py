#!/usr/bin/env python3
"""技术蓝图文档的脱敏与伪代码口径扫描。

对文档的本地工作稿（Markdown 或 SVG）做机械检查，找出不该出现在文档里的内容：
替换表里的真实名、文件路径、链接、提交号、非 C# 的代码块等。

用法:
    python desensitize_scan.py <工作稿.md> [--tokens <真实名清单.txt>] [--allow-lang csharp,latex,csv]

真实名清单每行一个：
    普通行        按子串匹配，英文不区分大小写
    w:<词>        按整词匹配，适合很短的代号
    re:<正则>     按正则匹配
    # 开头        注释

退出码: 0 没有命中项（可能有警告） / 1 有命中项 / 2 用法或文件错误
"""

import argparse
import re
import sys

BUILTIN_HITS = [
    ("Windows 路径", re.compile(r"\b[A-Za-z]:[\\/][^\s`'\"<>|]+")),
    ("版本库路径", re.compile(r"(?<![\w:/])//[\w.-]+/[\w./-]+")),
    ("带扩展名的多级路径", re.compile(r"(?<![\w:/.])(?:[\w.-]+/){2,}[\w.-]+\.[A-Za-z]{1,6}\b")),
    # SVG 根节点必须写 xmlns 命名空间，它不是外部链接
    ("链接", re.compile(r"https?://(?!www\.w3\.org/)[^\s)>\]\"']+")),
    ("邮箱", re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("提交号", re.compile(r"\bCL\s*#?\s*\d{3,}\b", re.IGNORECASE)),
    ("IP 地址", re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")),
]

BUILTIN_WARNS = [
    ("疑似真实命名空间", re.compile(r"\b[A-Z][A-Za-z0-9]+(?:\.[A-Z][A-Za-z0-9]+){2,}\b")),
    ("疑似哈希或令牌", re.compile(r"\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{12,40}\b")),
    ("具体日期", re.compile(r"\b20\d{2}-\d{2}-\d{2}\b")),
]

FENCE = re.compile(r"^\s*```+\s*([A-Za-z0-9_+#-]*)\s*$")
HTML_CODE_LANG = re.compile(r'<code class="language-([A-Za-z0-9_+#-]+)"')


def load_tokens(path):
    """读取真实名清单，返回 [(显示名, 正则)]。"""
    rules = []
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("re:"):
                rules.append((line, re.compile(line[3:])))
            elif line.startswith("w:"):
                word = line[2:].strip()
                rules.append((word, re.compile(r"(?<![A-Za-z0-9_])" + re.escape(word) + r"(?![A-Za-z0-9_])", re.IGNORECASE)))
            else:
                rules.append((line, re.compile(re.escape(line), re.IGNORECASE)))
    return rules


def scan(lines, token_rules, allowed_langs):
    hits, warns = [], []
    in_fence = False
    for no, line in enumerate(lines, 1):
        m = FENCE.match(line)
        if m:
            if not in_fence:
                lang = m.group(1).lower()
                # 没写语言的代码块按纯文本示意处理，不算违规；写了别的语言才算
                if lang and lang not in allowed_langs:
                    hits.append((no, "非 C# 代码块", "```" + lang, line))
                in_fence = True
            else:
                in_fence = False
            continue

        # HTML 文档里的代码块
        for lang in HTML_CODE_LANG.findall(line):
            if lang.lower() not in allowed_langs:
                hits.append((no, "非 C# 代码块", f'language-{lang}', line))

        for name, rx in token_rules:
            for found in rx.finditer(line):
                hits.append((no, "真实名", found.group(0), line))
        for kind, rx in BUILTIN_HITS:
            for found in rx.finditer(line):
                hits.append((no, kind, found.group(0), line))
        for kind, rx in BUILTIN_WARNS:
            for found in rx.finditer(line):
                warns.append((no, kind, found.group(0), line))
    return hits, warns


def show(title, items):
    print(f"\n{title}（{len(items)} 处）")
    for no, kind, text, line in items:
        excerpt = line.strip()
        if len(excerpt) > 100:
            excerpt = excerpt[:100] + "…"
        print(f"  第 {no} 行 [{kind}] {text}")
        print(f"      {excerpt}")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="技术蓝图文档的脱敏与伪代码口径扫描")
    ap.add_argument("mirror", help="文档的本地工作稿（Markdown 或 SVG）")
    ap.add_argument("--tokens", help="真实名清单，每行一个")
    ap.add_argument("--allow-lang", default="csharp,cs,latex,csv,markdown,text",
                    help="允许出现的代码块语言，逗号分隔")
    args = ap.parse_args()

    try:
        with open(args.mirror, encoding="utf-8") as f:
            lines = f.read().splitlines()
        token_rules = load_tokens(args.tokens) if args.tokens else []
    except OSError as e:
        print(f"读取失败: {e}")
        return 2
    except re.error as e:
        print(f"真实名清单里的正则有误: {e}")
        return 2

    allowed = {s.strip().lower() for s in args.allow_lang.split(",") if s.strip()}
    hits, warns = scan(lines, token_rules, allowed)

    print(f"扫描 {args.mirror}：{len(lines)} 行，真实名规则 {len(token_rules)} 条")
    if not args.tokens:
        print("提示：没有提供真实名清单，只做了内置规则检查。")
    if hits:
        show("命中项，必须改掉", hits)
    if warns:
        show("警告项，逐条人工确认", warns)
    if not hits and not warns:
        print("没有命中项，也没有警告项。")
    elif not hits:
        print("\n没有命中项。")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
