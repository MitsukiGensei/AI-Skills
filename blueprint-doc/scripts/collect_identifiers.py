#!/usr/bin/env python3
"""从读过的源文件里收集"定义出来的"标识符，生成脱敏扫描用的真实名清单。

写文档的人读过源码后，很容易在伪代码里不自觉地沿用原来的类名、函数名和常量名。
本脚本把源文件中定义的类型名、函数名、常量名提取出来，交给 desensitize_scan.py 做整词匹配。

用法:
    python collect_identifiers.py <源文件> [<源文件> ...] [-o 清单.txt] [--min-len 8]

输出每行一个 `w:<标识符>`。只收"至少两个单词拼成、长度不小于 --min-len"的名字，
单个常见词（Update、Query、Rebuild 之类）不收，否则扫描全是噪声。
提取靠正则，不保证完整；它是替换表的补充，不是替代。

退出码: 0 成功 / 2 没有可读的输入文件
"""

import argparse
import re
import sys

# 各语言里"定义"的写法。只抓定义，不抓调用，所以引擎和标准库的名字不会混进来。
PATTERNS = [
    # C# / Java / C++ 风格：类型定义
    re.compile(r"\b(?:class|struct|interface|enum)\s+([A-Za-z_]\w*)"),
    # C# 风格：带至少一个修饰符的方法定义
    re.compile(
        r"^\s*(?:(?:public|private|protected|internal|static|override|virtual|abstract|sealed|async|unsafe|extern|new|readonly)\s+)+"
        r"[\w<>\[\],.?]+\s+([A-Za-z_]\w*)\s*\(",
        re.MULTILINE,
    ),
    # C# 风格：常量
    re.compile(r"\bconst\s+[\w.<>]+\s+([A-Za-z_]\w*)\s*="),
    # Lua：function A.B:Name( / function Name(
    re.compile(r"\bfunction\s+(?:[\w.]+[.:])?([A-Za-z_]\w*)\s*\("),
    # Lua：local NAME = （全大写常量）
    re.compile(r"^\s*local\s+([A-Z][A-Z0-9_]{3,})\s*=", re.MULTILINE),
    # Lua：class("A.B.Name")
    re.compile(r"\bclass\(\s*[\"'](?:[\w]+\.)*([A-Za-z_]\w*)[\"']"),
    # Python：def / class
    re.compile(r"^\s*(?:def|class)\s+([A-Za-z_]\w*)", re.MULTILINE),
    # 着色器：全局或材质属性
    re.compile(r"^\s*(?:float\d?|half\d?|int|sampler2D|TEXTURE2D\()\s*(_[A-Za-z]\w*)", re.MULTILINE),
]

# 框架生命周期与约定俗成的名字，任何项目都会有，不算专有
STOPLIST = {
    "onenable", "ondisable", "ondestroy", "lateupdate", "fixedupdate", "onvalidate",
    "tostring", "gethashcode", "getenumerator", "movenext", "onenter", "onleave",
    "onupdate", "onlateupdate", "oncreate", "onclose", "onopen", "supersctor",
    "initialize", "getinstance", "oncompleted", "ondrawgizmos",
}

HUMP = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z0-9]+|[A-Z]+")


def word_count(name):
    """按驼峰和下划线切词，返回单词数。"""
    return sum(len(HUMP.findall(part)) for part in name.split("_") if part)


def collect(paths, min_len):
    names, read = set(), 0
    for path in paths:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError as e:
            print(f"跳过 {path}: {e}", file=sys.stderr)
            continue
        read += 1
        for rx in PATTERNS:
            for m in rx.finditer(text):
                raw = m.group(1)
                core = raw.lstrip("_")
                if len(core) < min_len or word_count(core) < 2:
                    continue
                if core.lower() in STOPLIST:
                    continue
                # 带下划线前缀的名字两种写法都收：文档里可能带着前缀写，也可能去掉前缀写
                names.add(core)
                if raw != core:
                    names.add(raw)
    return names, read


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description="从源文件收集定义的标识符，生成脱敏扫描用的真实名清单")
    ap.add_argument("sources", nargs="+", help="写文档时读过的源文件")
    ap.add_argument("-o", "--output", help="输出文件；不给则打印到标准输出")
    ap.add_argument("--min-len", type=int, default=8, help="标识符的最小长度，默认 8")
    args = ap.parse_args()

    names, read = collect(args.sources, args.min_len)
    if read == 0:
        print("没有可读的输入文件。", file=sys.stderr)
        return 2

    lines = ["# 由 collect_identifiers.py 从源文件收集；按整词匹配"]
    lines += [f"w:{n}" for n in sorted(names, key=lambda s: (s.lower(), s))]
    out = "\n".join(lines) + "\n"

    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="\n") as f:
            f.write(out)
        print(f"从 {read} 个文件收集到 {len(names)} 个标识符，已写入 {args.output}")
    else:
        sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
