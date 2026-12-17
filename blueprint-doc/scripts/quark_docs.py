#!/usr/bin/env python3
"""技术蓝图文档在夸克网盘上的存取：列目录、取回、整份替换上传。

底层调用 quarkclouddrive 技能的 CLI，并把它的几个坑封装掉：
- FID 是带时效的加密令牌，每次操作前现查，不缓存；
- 一次 move 传多个 FID 会报"文件不存在"，这里一次只移一个；
- 没有删除和覆盖上传，替换时先把旧版整个文件夹移进历史目录，再上传新版；
- browse 会往当前目录写 JSONL，这里固定在系统临时目录里运行 CLI。

用法:
    python quark_docs.py ls   <网盘目录>
    python quark_docs.py pull <网盘目录> <本地目录>
    python quark_docs.py push <本地文档文件夹>... <网盘父目录> [--replace] [--dry-run]

网盘路径从根目录写起，用 / 分隔，例如 "AI技术文档/轻量对象框架技术指引"。
可选全局参数 --session-id、--session-input 原样转给 CLI。

push 的行为:
    目标位置 <网盘父目录>/<本地文件夹名> 不存在 → 直接上传整个文件夹。
    已存在且带 --replace → 先把它移到 <网盘父目录>/_历史版本/<时间戳>/，再上传。
    已存在但没带 --replace → 报错退出，不做任何改动。

退出码: 0 成功 / 1 操作失败 / 2 用法错误
"""

import argparse
import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CLI = Path.home() / ".claude" / "skills" / "quarkclouddrive" / "scripts" / "quark-drive.cjs"
WORK = Path(tempfile.gettempdir()) / "quark-docs-cli"
HISTORY = "_历史版本"
SESSION = []


class QuarkError(Exception):
    pass


def run(*args):
    """调用 CLI，返回 (result 行, artifact 行, list 行列表)。非零结果抛 QuarkError。"""
    WORK.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["node", str(CLI), *args, *SESSION], cwd=WORK, capture_output=True)
    result, artifact, items = None, None, []
    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        kind = d.get("type")
        if kind == "result":
            result = d
        elif kind == "artifact":
            artifact = d
        elif kind == "list":
            items.append(d)
    if result is None:
        raise QuarkError(f"{args[0]} 没有返回结果: {proc.stderr.decode('utf-8', 'replace')[-300:]}")
    notice = (result.get("notice") or {}).get("text")
    if notice:
        print(f"NOTICE: {notice}")
    if result.get("code") != 0:
        raise QuarkError(f"{args[0]} 失败 code={result.get('code')} msg={result.get('msg')}")
    return result, artifact, items


def browse(fid):
    _, artifact, _ = run("browse", "--parent-fid", fid, "--all")
    if not artifact:
        raise QuarkError("browse 没有返回完整清单")
    with open(artifact["data"]["file_path"], encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()]


def is_dir(item):
    return item.get("file_type") == "0"


def split(path):
    return [p for p in path.replace("\\", "/").split("/") if p]


def find(path):
    """只读地逐级查找，返回 (条目, 父目录 fid)；不存在返回 (None, 父目录 fid 或 None)。"""
    fid, item = "0", None
    parts = split(path)
    for i, name in enumerate(parts):
        hit = next((x for x in browse(fid) if x["filename"] == name), None)
        if hit is None:
            return None, (fid if i == len(parts) - 1 else None)
        if i < len(parts) - 1 and not is_dir(hit):
            return None, None
        item, parent = hit, fid
        fid = hit["fid"]
    return item, ("0" if not parts else parent)


def ensure_dir(path):
    """按路径定位目录，缺的逐级建出来；同名目录已存在时直接返回它的 fid。"""
    if not split(path):
        return "0"
    result, _, _ = run("create-folder", "--dir-path", "/".join(split(path)), "--parent-fid", "0")
    return result["data"]["fid"]


def cmd_ls(path):
    fid = "0"
    if split(path):
        item, _ = find(path)
        if item is None or not is_dir(item):
            raise QuarkError(f"目录不存在: {path}")
        fid = item["fid"]
    for x in sorted(browse(fid), key=lambda e: (not is_dir(e), e["filename"])):
        stamp = datetime.datetime.fromtimestamp(x.get("updated_at", 0) / 1000).strftime("%Y-%m-%d %H:%M")
        print(f"{'[目录]' if is_dir(x) else '      '} {x['filename']}  {'' if is_dir(x) else x.get('size')}  {stamp}")


def pull_dir(fid, local, skip_history=True):
    local.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="quark-pull-"))
    count = 0
    for x in browse(fid):
        if is_dir(x):
            if skip_history and x["filename"] == HISTORY:
                continue
            count += pull_dir(x["fid"], local / x["filename"], skip_history)
            continue
        result, _, _ = run("download", "--fid", x["fid"], "--output-dir", str(tmp), "--overwrite")
        src = Path(result["data"]["filePath"])
        dst = local / x["filename"]
        shutil.move(str(src), str(dst))
        if dst.stat().st_size != x.get("size"):
            raise QuarkError(f"大小不符: {dst} 本地 {dst.stat().st_size} / 网盘 {x.get('size')}")
        count += 1
    shutil.rmtree(tmp, ignore_errors=True)
    return count


def cmd_pull(remote, local):
    item, _ = find(remote)
    if item is None or not is_dir(item):
        raise QuarkError(f"目录不存在: {remote}")
    n = pull_dir(item["fid"], Path(local))
    print(f"已取回 {n} 个文件到 {local}（跳过 {HISTORY}）")


def cmd_push(locals_, remote_parent, replace, dry_run, stamp=None):
    # 一次推多份文档时共用一个时间戳，被替换的旧版落在同一个历史目录里；
    # 中途失败后续跑时，用 --stamp 接着用上一次的时间戳
    stamp = stamp or datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    for local in locals_:
        # 命令行在临时目录里运行，相对路径必须先转成绝对路径
        push_one(Path(local).resolve(), remote_parent, replace, dry_run, stamp)


def push_one(local, remote_parent, replace, dry_run, stamp):
    if not local.is_dir():
        raise QuarkError(f"本地文件夹不存在: {local}")
    files = [p for p in local.rglob("*") if p.is_file()]
    target = "/".join(split(remote_parent) + [local.name])
    existing, _ = find(target)
    history = "/".join(split(remote_parent) + [HISTORY, stamp])

    if existing is not None and not replace and not dry_run:
        raise QuarkError(f"网盘上已有 {target}，要替换请加 --replace")
    print(f"本地 {len(files)} 个文件 → 网盘 {target}")
    if existing is not None:
        print(f"旧版整个文件夹先移到 {history}/" + ("" if replace else "（实际执行需要加 --replace）"))
    if dry_run:
        for p in files:
            print(f"  上传 {p.relative_to(local).as_posix()}  ({p.stat().st_size})")
        return

    parent_fid = ensure_dir(remote_parent)
    if existing is not None:
        hist_fid = ensure_dir(history)
        old_fid = ensure_dir(target)  # 现取一个新的 fid，不用 find 里那份
        run("move", old_fid, "--target-fid", hist_fid)
        print(f"已移走旧版 → {history}/{local.name}")
    result, _, items = run("upload", str(local), "--parent-fid", parent_fid)
    failed = [i for i in items if i.get("code") != 0]
    print(f"上传完成：成功 {result['data'].get('successCount')} 个，失败 {len(failed)} 个，"
          f"秒传 {result['data'].get('instantUploadCount')} 个")
    if failed or result["data"].get("successCount") != len(files):
        raise QuarkError(f"上传数量不符：本地 {len(files)}，成功 {result['data'].get('successCount')}")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="技术蓝图文档在夸克网盘上的存取")
    ap.add_argument("--session-id")
    ap.add_argument("--session-input")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ls")
    p.add_argument("remote", nargs="?", default="")
    p = sub.add_parser("pull")
    p.add_argument("remote")
    p.add_argument("local")
    p = sub.add_parser("push")
    p.add_argument("local", nargs="+")
    p.add_argument("remote_parent")
    p.add_argument("--replace", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--stamp", help="历史目录的时间戳，续跑上一次中断的推送时沿用它")
    args = ap.parse_args()

    if args.session_id:
        SESSION.extend(["--session-id", args.session_id])
    if args.session_input:
        SESSION.extend(["--session-input", args.session_input])
    if not CLI.is_file():
        print(f"找不到夸克网盘 CLI: {CLI}，先安装 quarkclouddrive 技能")
        return 2
    try:
        if args.cmd == "ls":
            cmd_ls(args.remote)
        elif args.cmd == "pull":
            cmd_pull(args.remote, args.local)
        else:
            cmd_push(args.local, args.remote_parent, args.replace, args.dry_run, args.stamp)
    except QuarkError as e:
        print(f"失败: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
