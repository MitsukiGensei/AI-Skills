"""
@author MitsukiGensei
date 2026/10/30
AI 工作区初始化：以项目 .claude/ 为唯一源，把发起工具的 skill 目录用 junction 接过去、补齐入口文件说明；
按 P4 server 把 Claude Code、Codex 与发起工具的项目记忆接到同一个共享库，已有记忆先合并再接入。

子命令：
  workspaces         判断当前项目是不是 P4 工作区，列出本机同一 P4 server 的全部工作区，只读
  plan               预演 apply，只读
  apply              执行；默认只做当前工作区，--all 连本机同一 P4 server 的其他工作区一起做
  check              同 plan，有待办或问题时退出码为 1
  import-candidates  列出还没并进共享库的 Codex 原生记忆（--show <id> 看全文）
  mark-imported      记录某些 Codex 记忆已处理（imported / skipped）
  register-agent     把清单里没有的工具（如 ZCode）登记进 agents.json
  memory-index       记忆库两级索引：重建；--migrate 把扁平索引迁移成两级
"""

import argparse
import base64
import contextlib
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys


HOME =Path(os.environ.get("AI_INIT_HOME") or Path.home()).resolve()  # AI_INIT_HOME 仅供自测，把用户目录换成沙盒
SKILL_DIR = Path(__file__).resolve().parent.parent
SHARED_ROOT = HOME / ".claude" / "shared-memory"
REGISTRY = SHARED_ROOT / "registry.json"
MERGE_ROOT = SHARED_ROOT / ".merge"
PROJECT_BEGIN, PROJECT_END = "<!-- ai-links:begin -->", "<!-- ai-links:end -->"
MEMORY_BEGIN, MEMORY_END = "<!-- shared-memory:begin -->", "<!-- shared-memory:end -->"
LEGACY_MEMORY_BLOCK = re.compile(r"<!-- ([\w.-]+)-shared-memory:begin -->.*?<!-- \1-shared-memory:end -->\n?", re.S)
INDEX_MAX_LINES, INDEX_MAX_BYTES = 200, 25_000
AGENTS_MD_LIMIT = 32 * 1024  # Codex project_doc_max_bytes 默认值
P4_HOST_NOISE = {"p4", "p4d", "perforce", "helix", "commit", "edge", "proxy", "broker", "replica"}
P4_PROTOCOLS = {"ssl", "ssl4", "ssl6", "ssl46", "ssl64", "tcp", "tcp4", "tcp6", "tcp46", "tcp64"}
STAMP = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
_PLANNED_LIBS = set()


# ---------------------------------------------------------------- 报告

class Report:
    def __init__(self, dry):
        self.dry, self.lines, self.todos, self.todo_keys = dry, [], [], set()
        self.acted = self.problems = self.deferred = 0
        self.keys = []        # 与 todos 等长：待办的去重键，None 表示只属于本工作区
        self.routine = set()  # 已到位 / 例行说明的行号，多工作区汇总时不逐行列出
        self.syncs = []       # [(行号, 文件, 原因, 附注)]：其他工作区里没改的受控文件，汇总时按原因并成一行

    def ok(self, msg):
        self.routine.add(len(self.lines))
        self.lines.append("[OK]   " + msg)

    def info(self, msg):
        self.lines.append("[INFO] " + msg)

    def note(self, msg):
        """每个工作区都一样的例行说明：单工作区照常输出，多工作区汇总时收起。"""
        self.routine.add(len(self.lines))
        self.lines.append("[INFO] " + msg)

    def act(self, msg):
        self.lines.append(("[PLAN] " if self.dry else "[DONE] ") + msg)
        self.acted += 1

    def warn(self, msg):
        self.lines.append("[WARN] " + msg)
        self.problems += 1

    def defer(self, msg, name, kind, note=""):
        """其他工作区里的 P4 受控文件与生成结果不一致：不在那边改，等它 sync。"""
        self.syncs.append((len(self.lines), name, kind, note))
        self.lines.append("[SYNC] " + msg)
        self.deferred += 1

    def todo(self, msg, key=None):
        if key and key in self.todo_keys:
            return
        self.todo_keys.add(key)
        self.todos.append(msg)
        self.keys.append(key)

    def emit(self):
        print("\n".join(self.lines))
        if self.todos:
            print("\n待办（脚本做不了，需要接着处理）：")
            for i, msg in enumerate(self.todos, 1):
                print(f"  {i}. {msg}")
        verb = "计划执行" if self.dry else "已执行"
        print(f"\n小结：{verb} {self.acted} 项，问题 {self.problems} 项，待办 {len(self.todos)} 项。")


SYNC_KINDS = {
    "behind": ("落后 head", "在该工作区 p4 sync 后重跑本命令"),
    "pending": ("depot 最新版里也没有这些内容", "等当前工作区的 CL 提交、该工作区 p4 sync 之后重跑本命令"),
    "foreign": ("在另一条 stream 上", "它的受控文件不随当前 stream 的提交更新，到该工作区自己的会话里跑本 skill"),
}


def emit_all(sections, dry):
    """多工作区汇总。sections: [(标题, 待办前缀, Report, 是否收起已到位的行)]。
    带去重键的待办是记忆库级 / 工具级的，全局只列一次；其余标明属于哪个工作区。"""
    todos, seen, settled = [], set(), []
    waiting = {kind: [] for kind in SYNC_KINDS}
    acted = problems = 0
    for title, tag, rep, compact in sections:
        merged = {i for i, _, _, _ in rep.syncs} if compact else set()
        shown = [line for i, line in enumerate(rep.lines) if i not in merged and not (compact and i in rep.routine)]
        for kind, (reason, _) in SYNC_KINDS.items():
            names = [name + (f"（{note}）" if note else "") for _, name, k, note in rep.syncs if k == kind]
            if names:
                waiting[kind].append(tag)
                if compact:
                    shown.append(f"[SYNC] {len(names)} 个 P4 受控文件这里不改（{reason}）：{'、'.join(names)}")
        hidden = sum(1 for i in rep.routine if compact)
        if shown:
            print(f"\n===== {title} =====")
            print("\n".join(shown))
            if hidden:
                print(f"       （另有 {hidden} 项已到位，未逐行列出）")
        else:
            settled.append(title)
        acted, problems = acted + rep.acted, problems + rep.problems
        for msg, key in zip(rep.todos, rep.keys):
            if key:
                if key in seen:
                    continue
                seen.add(key)
            todos.append(msg if key or not tag else f"[{tag}] {msg}")
    if settled:
        print(f"\n===== 已全部到位、本次无动作的工作区（{len(settled)} 个） =====")
        print("\n".join("  " + title for title in settled))
    for kind, (reason, fix) in SYNC_KINDS.items():
        if waiting[kind]:
            todos.append(f"{len(waiting[kind])} 个工作区有 P4 受控文件没跟上（{reason}），脚本没有在那边改：{fix}。"
                         f"工作区：{'、'.join(waiting[kind])}")
    if todos:
        print("\n待办（脚本做不了，需要接着处理）：")
        for i, msg in enumerate(todos, 1):
            print(f"  {i}. {msg}")
    verb = "计划执行" if dry else "已执行"
    count = sum(1 for _, tag, _, _ in sections if tag)
    print(f"\n小结：{count} 个工作区，{verb} {acted} 项，问题 {problems} 项，待办 {len(todos)} 项。")
    return bool(todos)


# ---------------------------------------------------------------- 文件与链接

def expand(path):
    return HOME / path[2:] if path.startswith("~/") else Path(path)


def posix(path):
    return str(path).replace("\\", "/")


def strip_prefix(path):
    text = str(path)
    return text[4:] if text.startswith("\\\\?\\") else text


def samepath(a, b):
    return os.path.normcase(os.path.abspath(strip_prefix(a))) == os.path.normcase(os.path.abspath(strip_prefix(b)))


def is_under(path, root):
    child = os.path.normcase(os.path.abspath(strip_prefix(path))).rstrip("\\/")
    base = os.path.normcase(os.path.abspath(strip_prefix(root))).rstrip("\\/")
    return child == base or child.startswith(base + os.sep)


def is_link(path):
    return os.path.isjunction(path) or path.is_symlink()


def link_state(link, target):
    """返回 (状态, 实际指向)：ok / wrong / missing / empty / real / file。"""
    if is_link(link):
        actual = Path(strip_prefix(os.readlink(link)))
        return ("ok" if samepath(actual, target) else "wrong"), actual
    if not link.exists():
        return "missing", None
    if link.is_dir():
        return ("real" if any(link.iterdir()) else "empty"), None
    return "file", None


def make_link(link, target):
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(Path(target).resolve()), str(link))
    else:
        os.symlink(target, link, target_is_directory=True)


def read_text(path):
    """读成 LF 文本，同时返回原文件是否 CRLF。"""
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    crlf = text.count("\r\n") * 2 >= text.count("\n") and "\r\n" in text
    return text.replace("\r\n", "\n"), crlf


def encode(text, crlf):
    text = text.replace("\r\n", "\n")
    return (text.replace("\n", "\r\n") if crlf else text).encode("utf-8")


def same_content(a, b):
    norm = lambda p: p.read_bytes().removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n").rstrip()
    return norm(a) == norm(b)


def upsert_block(text, begin, end, block, top=True):
    start, stop = text.find(begin), text.find(end)
    if start >= 0 and stop > start:
        return text[:start] + block + text[stop + len(end):]
    if not text.strip():
        return block + "\n"
    return block + "\n\n" + text.lstrip("\n") if top else text.rstrip("\n") + "\n\n" + block + "\n"


def run(cmd, cwd=None, input_bytes=None, timeout=60):
    # p4 认当前目录看的是环境变量 PWD（从 bash 类 shell 启动时会带着），不是进程真实的工作目录：
    # 不同步的话，换目录跑 p4 仍会按原目录找 P4CONFIG，认成原来那个 client
    env = dict(os.environ, PWD=str(cwd)) if cwd else None
    try:
        result = subprocess.run(cmd, cwd=cwd, env=env, input=input_bytes, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)
    decode = lambda data: data.decode("utf-8", "replace").replace("\r\n", "\n")  # Windows 下 p4 输出带 CR，字段比较会失配
    return result.returncode, decode(result.stdout), decode(result.stderr)


# ---------------------------------------------------------------- 配置

def load_agents():
    return json.loads((SKILL_DIR / "agents.json").read_text(encoding="utf-8"))["agents"]


def load_registry():
    if REGISTRY.is_file():
        data = json.loads(REGISTRY.read_text(encoding="utf-8"))
    else:
        data = {}
    data.setdefault("version", 1)
    data.setdefault("ports", {})
    data.setdefault("libraries", {})
    return data


def save_registry(registry):
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY.write_bytes(encode(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", True))


REGISTER_HINT = ("新工具先登记：python -X utf8 \"{script}\" register-agent <名字> --label <显示名> --home <用户级目录> "
                 "--asset <资产>=<方式>[:<路径>]（可多次，如 skills=link:.zcode/skills hooks=claude-hooks:.zcode/settings.json）"
                 " --entry-file <项目入口文件> --user-skill-link <用户级 skill 目录> --user-entry <用户级全局指令文件> "
                 "--env <本工具注入的环境变量名>；取值依据见 SKILL.md「未登记的工具」")


def resolve_agents(spec, cfgs, rep):
    hint = REGISTER_HINT.format(script=posix(Path(__file__)))
    if spec in (None, "", "auto"):
        hits = [name for name, cfg in cfgs.items() if any(os.environ.get(var) for var in cfg.get("env", []))]
        if len(hits) != 1:
            sys.exit(f"无法唯一识别发起本 skill 的 AI 工具（环境变量命中：{hits or '无'}）。"
                     f"用 --agent 指定，已登记：{', '.join(cfgs)}。\n{hint}")
        rep.info(f"按环境变量识别发起工具：{hits[0]}")
        return hits
    names = [name.strip().lower() for name in spec.split(",") if name.strip()]
    unknown = [name for name in names if name not in cfgs]
    if unknown:
        sys.exit(f"未登记的工具：{unknown}；已登记：{', '.join(cfgs)}。\n{hint}")
    for name in names:
        if not cfgs[name].get("verified"):
            rep.info(f"{cfgs[name]['label']} 的路径未在本机实测过，接入后在该工具里确认能看到项目 skill")
    return names


# ---------------------------------------------------------------- 项目与 P4

def find_project(start):
    start = start.resolve()
    for folder in [start, *start.parents]:
        if samepath(folder, HOME):
            break
        if (folder / ".claude").is_dir() and ((folder / "CLAUDE.md").is_file() or (folder / ".claude/skills").is_dir()):
            return folder, None
    subs = [c for c in start.iterdir() if c.is_dir() and (c / ".claude").is_dir() and (c / "CLAUDE.md").is_file()]
    if len(subs) == 1:
        return subs[0], f"当前目录不是项目目录，改用子目录 {subs[0]}；AI 工具应当从这里启动，否则读不到项目配置"
    sys.exit(f"从 {start} 往上找不到含 .claude/ 的项目目录；用 --project 指定")


def p4_set(cwd, var):
    code, out, _ = run(["p4", "set", "-q", var], cwd=cwd, timeout=20)
    line = out.strip().splitlines()[0] if code == 0 and out.strip() else ""
    return line.split("=", 1)[1].strip() if "=" in line else ""


def norm_port(port):
    port = port.strip().lower()
    head = port.split(":", 1)[0]
    return port.split(":", 1)[1] if head in P4_PROTOCOLS and port.count(":") >= 2 else port


def derive_key(port):
    host = norm_port(port).rsplit(":", 1)[0]
    if re.fullmatch(r"[\d.]+", host):
        return "p4-" + host.replace(".", "-")
    tokens = [t for t in re.split(r"[-_]", host.split(".")[0]) if t]
    kept = [t for t in tokens if t not in P4_HOST_NOISE]
    return "-".join(kept or tokens)


def p4_probe(project):
    """返回 P4 信息；不是 P4 工作区或没装 p4 时返回 None。"""
    if not shutil.which("p4"):
        return None
    port = p4_set(project, "P4PORT")
    if not port:
        return None
    code, out, _ = run(["p4", "-ztag", "info"], cwd=project, timeout=30)
    fields = {}
    for line in out.splitlines():
        match = re.match(r"\.\.\. (\w+) ?(.*)", line)
        if match:
            fields.setdefault(match.group(1), match.group(2).strip())
    info = {"port": norm_port(port), "client": fields.get("clientName", ""), "root": fields.get("clientRoot", ""),
            "user": fields.get("userName", ""), "unicode": fields.get("unicode") == "enabled",
            "host": fields.get("clientHost", ""), "stream": fields.get("clientStream", ""),
            "online": code == 0 and "serverAddress" in fields}
    if info["online"]:
        info["in_workspace"] = bool(info["client"] and info["client"] != "*unknown*" and info["root"]
                                    and is_under(project, info["root"]))
    else:
        config = p4_set(project, "P4CONFIG")
        info["in_workspace"] = bool(config) and any((d / config).is_file() for d in [project, *project.parents])
    return info if info["in_workspace"] else None


@contextlib.contextmanager
def p4_client_env(client):
    """处理别的工作区时让 p4 认对 client：那边有 P4CONFIG 文件时它优先于环境变量，这里设了也不影响；
    没有（如直接用 P4V 的主工作区）就靠这个环境变量，否则 p4 会沿用当前会话的 client。"""
    old = os.environ.get("P4CLIENT")
    if client:
        os.environ["P4CLIENT"] = client
    try:
        yield
    finally:
        if client:
            if old is None:
                os.environ.pop("P4CLIENT", None)
            else:
                os.environ["P4CLIENT"] = old


def is_project(folder):
    return (folder / ".claude").is_dir() and (folder / "CLAUDE.md").is_file()


def p4_clients(project, user):
    """当前用户在这个 server 上的全部 client：[{client, Root, Host, Stream}]。"""
    code, out, _ = run(["p4", "-ztag", "clients", "-u", user], cwd=project, timeout=120)
    records, current = [], {}
    for line in out.splitlines():
        match = re.match(r"\.\.\. (\w+) ?(.*)", line)
        if not match:
            continue
        if match.group(1) == "client":
            current = {}
            records.append(current)
        current[match.group(1)] = match.group(2).strip()
    return code == 0, [rec for rec in records if rec.get("client")]


def discover_workspaces(project, p4, registry, key):
    """本机上与当前项目同一 P4 server 的全部工作区（当前的排第一）。
    一个 client 根目录下可能有好几个各带 .claude/ 的项目（例如 Client、Builder、DesignDocs…），它们的配置源不同：
    这里只取与当前项目相对位置相同的那个目录，不把兄弟项目算进来。
    来源：当前用户的 P4 client 里根目录在本机的，加上登记表里该记忆库已登记的。
    返回 (工作区列表, 没纳入的 client 统计, p4 clients 是否成功)。"""
    found = [{"project": project, "client": p4["client"], "stream": p4.get("stream", ""), "current": True}]
    skipped = {"别的机器": 0, "根目录不在本机": 0, "根目录下没有这个项目目录": 0}
    inside = Path(os.path.relpath(strip_prefix(project), strip_prefix(p4["root"])))

    def add(path, client, stream):
        if not any(samepath(path, item["project"]) for item in found):
            found.append({"project": path, "client": client, "stream": stream, "current": False})

    ok, records = p4_clients(project, p4["user"])
    host = (p4.get("host") or socket.gethostname()).lower()
    for rec in records:
        root = rec.get("Root", "")
        local_form = re.match(r"[A-Za-z]:[\\/]|\\\\", root) if os.name == "nt" else root.startswith("/")
        if (rec.get("Host") and rec["Host"].lower() != host) or not local_form:
            skipped["别的机器"] += 1
        elif not Path(root).is_dir():
            skipped["根目录不在本机"] += 1
        elif not is_project(Path(root) / inside):
            skipped["根目录下没有这个项目目录"] += 1
        else:
            add(Path(root) / inside, rec["client"], rec.get("Stream", ""))
    for item in registry["libraries"].get(key, {}).get("workspaces", []):
        if is_project(Path(item)):
            add(Path(item), None, "")
    return found, skipped, ok


def ws_tag(project):
    """工作区短名（末两级目录），待办里用来标明归属。"""
    return "/".join(project.parts[-2:])


class Deferred(RuntimeError):
    """其他工作区里的 P4 受控文件：只报告差异，不在那边改。kind 是 SYNC_KINDS 的键。"""

    def __init__(self, message, kind):
        super().__init__(message)
        self.kind = kind


class ProjectWriter:
    """项目内文件的写入：P4 工作区里先 checkout 再写（新文件写后 add），全部归入同一个新 CL；不 submit。
    local_only（--all / --workspace 带上的其他 P4 工作区）：受控文件一律不写、不开 CL，内容不一致时抛 Deferred。
    同一 stream 的工作区映射的是同一个 depot 文件，只该在当前工作区改一次、提交后其余靠 sync 取到；
    别的 stream 的受控文件要不要改由那边自己的会话决定。"""

    def __init__(self, project, p4, dry, rep, cl, description, local_only=False, foreign=""):
        self.project, self.p4, self.dry, self.rep = project, p4, dry, rep
        self.cl, self.description, self.created = cl, description, False
        self.local_only = bool(local_only and p4)
        self.foreign = foreign  # 与当前工作区不是同一条 stream 时，填它的 stream 名

    def rel(self, path):
        try:
            return posix(path.relative_to(self.project))
        except ValueError:
            return posix(path)

    def p4cmd(self, *args):
        return ["p4", *(["-C", "utf8"] if self.p4["unicode"] else []), *args]

    def deferred(self, path=None):
        """其他工作区里某个受控文件为什么没改；path 为空时只按 stream 判断。"""
        if self.foreign:
            return Deferred(f"在另一条 stream（{self.foreign}）上，其他工作区里不改它的受控文件", "foreign")
        fields = {}
        if path:
            _, out, _ = run(self.p4cmd("-ztag", "fstat", "-T", "haveRev,headRev,headAction", str(path)),
                            cwd=self.project, timeout=30)
            fields = dict(re.findall(r"\.\.\. (\w+) (.*)", out))
        head, have = fields.get("headRev"), fields.get("haveRev")
        if not path or (head and fields.get("headAction") not in ("delete", "move/delete") and have != head):
            revs = f"（have #{have or 'none'} / head #{head}）" if head else ""
            return Deferred(f"该工作区落后 head{revs}，其他工作区里不单独改，p4 sync 后重跑", "behind")
        return Deferred("depot 里的最新版也不是这个内容，其他工作区里不单独改，等当前工作区的 CL 提交后在该工作区 p4 sync 再重跑", "pending")

    def ensure_cl(self):
        if self.local_only:
            raise self.deferred()
        if self.cl:
            return self.cl
        spec =(f"Change: new\nClient: {self.p4['client']}\nUser: {self.p4['user']}\nStatus: new\n"
                f"Description:\n\t{self.description}\n")
        code, out, err = run(self.p4cmd("change", "-i"), cwd=self.project, input_bytes=spec.encode("utf-8"))
        match = re.search(r"Change (\d+) created", out)
        if code or not match:
            raise RuntimeError("p4 change -i 失败：" + (err or out).strip())
        self.cl, self.created = match.group(1), True
        self.rep.act(f"新建 pending CL {self.cl}：{self.description}")
        return self.cl

    def opened(self, path):
        code, out, _ = run(["p4", "-ztag", "fstat", "-T", "depotFile,headAction,action,change", str(path)],
                           cwd=self.project, timeout=30)
        fields = dict(re.findall(r"\.\.\. (\w+) (.*)", out))
        tracked = "depotFile" in fields and fields.get("headAction", "") not in ("delete", "move/delete")
        return tracked, fields.get("action"), fields.get("change")

    def open(self, path, mode):
        tracked, action, change = self.opened(path)
        if action:
            if change != self.cl:
                self.rep.warn(f"{self.rel(path)} 已在 CL {change} 里打开（{action}），没有挪动；收尾时确认它该归哪个 CL")
            return
        verb = "edit" if tracked else "add"
        if mode == "edit" and not tracked:
            return  # 本地有、depot 没有的文件：写完再 add
        code, out, err = run(self.p4cmd("-s", verb, "-c", self.ensure_cl(), str(path)), cwd=self.project)
        if code or "error:" in out:
            raise RuntimeError(f"p4 {verb} {self.rel(path)} 失败：" + (out + err).strip())

    def write(self, path, text, reason):
        data = encode(text, True)  # 项目文件一律 UTF-8 无 BOM + CRLF
        if path.is_file() and path.read_bytes() == data:
            self.rep.ok(f"{self.rel(path)}：{reason}，已是最新")
            return False
        if self.local_only:
            raise self.deferred(path)
        if self.dry:
            self.rep.act(f"写 {self.rel(path)}（{reason}）" + ("，P4 checkout 进新 CL" if self.p4 else ""))
            return True
        existed = path.is_file()
        if self.p4 and existed:
            self.open(path, "edit")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        actual = path.read_bytes()
        actual.decode("utf-8")
        assert not actual.startswith(b"\xef\xbb\xbf") and actual.count(b"\n") == actual.count(b"\r\n"), path
        if self.p4:
            try:
                self.open(path, "add")
            except RuntimeError:
                if not existed:
                    path.unlink()  # 新文件进不了 CL 就不留下，免得游离在 depot 之外
                raise
        self.rep.act(f"写 {self.rel(path)}（{reason}）")
        return True

    def checkout_only(self, path):
        if self.p4 and not self.dry:
            self.open(path, "edit")

    def finish(self):
        if self.p4 and self.cl and not self.dry:
            self.rep.todo(f"核对 CL {self.cl}：p4 opened -c {self.cl}，只应有本次的文件；不要 submit，交给用户决定")


def unwritten(rep, name, exc, note=""):
    """项目文件没写成：其他工作区里按规矩不改的记 [SYNC]，其余是问题。"""
    tail = f"；{note}" if note else ""
    if isinstance(exc, Deferred):
        rep.defer(f"{name} 与生成结果不一致：{exc}{tail}", name, exc.kind, note)
    else:
        rep.warn(f"{name} 未写入：{exc}{tail}")


# ---------------------------------------------------------------- 第一步：资产复用

# .claude/ 里各工具要复用的资产。目录型的可以 junction；hooks 来自 settings.json，MCP 来自 .mcp.json
ASSETS = ["skills", "rules", "agents", "commands", "workflows", "hooks", "mcp"]
ASSET_TITLE = {"skills": "skills", "rules": "rules", "agents": "agents", "commands": "commands",
               "workflows": "workflows", "hooks": "hooks", "mcp": "MCP"}
LINKABLE = {"skills", "rules", "agents", "commands", "workflows"}
MODES = {"source", "link", "native", "generator", "claude-hooks", "json-key", "toml-check", "route"}
BRIDGE_PY = ('python -X utf8 -c "import os,runpy,sys; from pathlib import Path; '
             "p=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'.claude/settings.json').is_file()); "
             "os.environ.setdefault('CLAUDE_PROJECT_DIR',str(p)); os.chdir(p); "
             "sys.argv=[str(p/{script!r}),*{args!r}]; runpy.run_path(sys.argv[0],run_name='__main__')\"")


def asset_source(project, asset):
    if asset == "hooks":
        return project / ".claude" / "settings.json"
    if asset == "mcp":
        return project / ".mcp.json"
    return project / ".claude" / asset


def has_generator(cfg, project):
    gen = cfg.get("generator")
    if not gen:
        return False
    if (project / gen["script"]).is_file():
        return True
    t_dir = gen.get("template_dir")
    t_files = gen.get("template_files") or {}
    return bool(t_dir and t_files and (SKILL_DIR / t_dir).is_dir())


def asset_modes(cfg, project):
    """{资产: 复用方式}。登记为 generator 但项目里和本 skill 模板里都没有生成脚本时退回 route（按 AGENTS.md 清单自读）。"""
    if cfg.get("source"):
        return {asset: {"mode": "source"} for asset in ASSETS}
    has_gen = has_generator(cfg, project)
    result = {}
    for asset in ASSETS:
        spec = dict(cfg.get("assets", {}).get(asset) or {"mode": "route"})
        if spec["mode"] == "generator" and not has_gen:
            spec = {"mode": "route", "fallback": True}
        result[asset] = spec
    return result


def ensure_ignored(project, link, asset, writer, rep):
    """P4 工作区里的链接必须先被 p4ignore 覆盖，否则 reconcile 会把链接里的文件当新增。"""
    if not writer.p4:
        return True
    code, out, _ = run(["p4", "ignores", "-i", str(link / "__probe__.md")], cwd=project, timeout=30)
    if code == 0 and "ignored" in out:
        return True
    name = (p4_set(project, "P4IGNORE") or "").split(";")[0].strip()
    root = Path(writer.p4["root"]) if writer.p4["root"] else project
    ignore_file = None
    for folder in [link.parent, *link.parent.parents]:
        if name and (folder / name).is_file():
            ignore_file = folder / name
            break
        if samepath(folder, root):
            break
    if not ignore_file:
        rep.warn(f"{writer.rel(link)} 没被 p4ignore 覆盖，也找不到 P4IGNORE 文件（{name or '未设置'}）；为免 reconcile 误加，未建该链接")
        return False
    entry = posix(link.relative_to(ignore_file.parent))
    text, _ = read_text(ignore_file)
    lines = [f"#AI 工具链接（ai-workspace-init 建的 junction，指向 .claude/{asset}，勿 reconcile）", entry]
    try:
        writer.write(ignore_file, text.rstrip("\n") + "\n\n" + "\n".join(lines) + "\n", f"p4ignore 加 {entry}")
    except RuntimeError as exc:
        unwritten(rep, ignore_file.name, exc, f"缺 {entry} 这一行，所以没建链接 {writer.rel(link)}")
        return False
    return True


def depot_files_under(project, path, p4):
    """depot 里该路径下有没有受控文件：有就不能把它整个换成链接，否则 sync 会把这些文件写进 .claude/。"""
    if not p4:
        return []
    code, out, _ = run(["p4", "files", "-e", posix(path) + "/..."], cwd=project, timeout=60)
    return [line.split("#")[0] for line in out.splitlines() if "#" in line] if code == 0 else []


def link_paths(cfg):
    return [spec["path"] for spec in cfg.get("assets", {}).values() if spec.get("mode") == "link"]


def scan_whole_dir_links(project, cfgs, rep):
    """工具目录整个 junction 到 .claude（旧做法）会让工具自己的受控文件落进 .claude/，被 reconcile 当成新增。"""
    claude = project / ".claude"
    dirs = set()
    for cfg in cfgs.values():
        for rel in link_paths(cfg):
            parts = Path(rel).parts
            dirs.update(Path(*parts[:i]).as_posix() for i in range(1, len(parts)))
        dirs.update(cfg.get("conflict_dirs", []))
    for rel in sorted(dirs):
        path = project / rel
        if is_link(path) and is_under(Path(strip_prefix(os.readlink(path))), claude):
            rep.warn(f"{rel} 整个是指向 {strip_prefix(os.readlink(path))} 的 junction：该工具在 depot 里的文件会被 sync 写进 "
                     f".claude/，reconcile 会把它们当新增提交到 .claude 所在的 stream")
            rep.todo(f"拆掉整目录链接 {rel}：cmd /c rmdir \"{path}\" → p4 sync -f \"{posix(path)}/...\" 取回实体文件 → "
                     f"把误落进 .claude/ 的该工具文件（p4 status 里 reconcile to add 的那些）删掉 → 重跑本 skill 建子目录链接")


def link_project_asset(project, cfg, asset, rel, writer, rep, dry):
    target = asset_source(project, asset)
    link = project / rel
    state, actual = link_state(link, target)
    if state == "ok":
        rep.ok(f"{cfg['label']} {asset}：{rel} → .claude/{asset}")
    elif state in ("missing", "empty"):
        tracked = depot_files_under(project, link, writer.p4)
        if tracked:
            rep.warn(f"depot 里 {rel} 下有 {len(tracked)} 个受控文件（如 {tracked[0]}），不能整个换成链接")
            rep.todo(f"把 agents.json 里 {cfg['label']} 的 {asset} 链接从 {rel} 改成它下面的子目录（如 {rel}/_claude）再重跑")
            return
        if not ensure_ignored(project, link, asset, writer, rep):
            return
        if not dry:
            if state == "empty":
                os.rmdir(link)
            make_link(link, target)
        rep.act(f"{cfg['label']} {asset}：建 junction {rel} → .claude/{asset}")
    elif state == "wrong":
        rep.warn(f"{rel} 是指向 {actual} 的链接，未改动；确认无用后 cmd /c rmdir \"{link}\" 再重跑")
    else:
        names = sorted(p.name for p in link.iterdir()) if link.is_dir() else []
        rep.warn(f"{rel} 是实体{'目录' if names else '文件'}，未改动：{', '.join(names[:12])}")
        rep.todo(f"{rel} 里的内容逐个核对：.claude/{asset} 已有的删掉，独有的挪进 .claude/{asset}（P4 add），清空后重跑本 skill 建链接")
    # 旧做法逐项建 junction（如每个 skill 一个），与总链接并存会出现两份；只删链接本身
    if link.parent.is_dir():
        for child in link.parent.iterdir():
            if child != link and is_link(child) and is_under(Path(strip_prefix(os.readlink(child))), target):
                if not dry:
                    os.rmdir(child) if os.name == "nt" else os.unlink(child)
                rep.act(f"删除旧的单项链接 {writer.rel(child)}（只删链接，不动目标）")


def ps1_bridge(script):
    body = ("$ProgressPreference='SilentlyContinue'; $d=(Get-Location).Path; while($d){ "
            "if(Test-Path -LiteralPath (Join-Path $d '.claude\\settings.json')){ $env:CLAUDE_PROJECT_DIR=$d; Set-Location $d; "
            "& (Join-Path $d '%s'); exit $LASTEXITCODE }; $d=Split-Path $d -Parent }; exit 0" % script.replace("/", "\\"))
    return ("powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -EncodedCommand "
            + base64.b64encode(body.encode("utf-16-le")).decode("ascii"))


def build_bridge_hooks(project, spec):
    """把 .claude/settings.json 的 hooks 转成「协议与 Claude Code 相同」的工具可用的清单：
    命令改成从当前目录往上找项目根、补 CLAUDE_PROJECT_DIR 后再跑同一个脚本；matcher 里的工具名按 tool_map 换。"""
    source = json.loads((project / ".claude" / "settings.json").read_text(encoding="utf-8")).get("hooks", {})
    tool_map, event_map = spec.get("tool_map", {}), spec.get("event_map", {})
    hooks, skipped, dropped = {}, [], []
    for event, groups in source.items():
        mapped_event = event_map.get(event, event)
        if not mapped_event:
            dropped.append(event)
            continue
        for group in groups:
            handlers = []
            for handler in group.get("hooks", []):
                command = handler.get("command", "")
                py = re.fullmatch(r'pythonw? "\$CLAUDE_PROJECT_DIR/([^"]+\.py)"(.*)', command)
                ps1 = re.fullmatch(r'powershell(?:\.exe)? .*-File "\$CLAUDE_PROJECT_DIR/([^"]+\.ps1)"\s*', command)
                if py:
                    args = shlex.split(py.group(2).strip()) if py.group(2).strip() else []
                    handlers.append(dict(handler, command=BRIDGE_PY.format(script=py.group(1), args=args)))
                elif ps1:
                    handlers.append(dict(handler, command=ps1_bridge(ps1.group(1))))
                else:
                    skipped.append(command[:80])
            if handlers:
                mapped = dict(group, hooks=handlers)
                if group.get("matcher"):
                    mapped["matcher"] = "|".join(dict.fromkeys(tool_map.get(t, t) for t in group["matcher"].split("|")))
                hooks.setdefault(mapped_event, []).append(mapped)
    return hooks, skipped, dropped


def write_json_key(project, rel, key, value, writer, rep, reason):
    path = project / rel
    data = {}
    if path.is_file():
        try:
            data = json.loads(read_text(path)[0] or "{}")
        except ValueError as exc:
            rep.warn(f"{rel} 不是合法 JSON（{exc}），未改动")
            return
    data[key] = value
    try:
        writer.write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", reason)
    except RuntimeError as exc:
        unwritten(rep, rel, exc)


def apply_assets(project, cfg, writer, rep, dry):
    """按登记的复用方式处理发起工具的各项资产；返回是否需要跑生成器。"""
    need_generator = False
    for asset, spec in asset_modes(cfg, project).items():
        source = asset_source(project, asset)
        if not source.exists() or spec["mode"] == "source":
            continue
        mode = spec["mode"]
        if mode == "link":
            link_project_asset(project, cfg, asset, spec["path"], writer, rep, dry)
        elif mode == "native":
            rep.ok(f"{cfg['label']} {asset}：工具直接读 .claude/{asset}")
        elif mode == "generator":
            need_generator = True
        elif mode == "claude-hooks":
            hooks, skipped, dropped = build_bridge_hooks(project, spec)
            write_json_key(project, spec["file"], "hooks", hooks, writer, rep, f"{cfg['label']} hook 桥（由 .claude/settings.json 生成）")
            if dropped:
                rep.info(f"{cfg['label']} 没有 {', '.join(dropped)} 事件（event_map 置空），这些 hook 在它里面不执行，按 AGENTS.md 清单自查")
            if skipped:
                rep.warn(f"{cfg['label']} hook 桥跳过 {len(skipped)} 条无法转换的命令：{'; '.join(skipped[:4])}")
            rep.todo(f"{cfg['label']}：在该工具里改一个 .lua 或触发一次编辑，确认 hook 真的执行（协议与 Claude Code 不同就不会生效）；"
                     f"它要求审核 hooks 的话请用户审核", key=f"verify-hooks-{cfg['label']}")
        elif mode == "json-key":
            servers = json.loads(read_text(source)[0] or "{}").get("mcpServers", {})
            write_json_key(project, spec["file"], spec.get("key", "mcpServers"), servers, writer, rep,
                           f"{cfg['label']} MCP（由 .mcp.json 同步）")
        elif mode == "toml-check":
            names = set(json.loads(read_text(source)[0] or "{}").get("mcpServers", {}))
            target = project / spec["file"]
            have = set(re.findall(r"(?m)^\[mcp_servers\.([\w.-]+)\]", read_text(target)[0])) if target.is_file() else set()
            missing = sorted(names - have)
            if missing:
                rep.todo(f"{spec['file']} 缺 .mcp.json 里的 MCP 服务 {', '.join(missing)}：照 .mcp.json 的 command/args 补 [mcp_servers.<名字>] 段")
            else:
                rep.ok(f"{cfg['label']} MCP：{spec['file']} 已含 .mcp.json 的全部服务")
        elif mode == "route":
            if asset == "hooks":
                rep.todo(f"{cfg['label']} 没有机械接入 .claude/settings.json 的 hooks，那些检查在它里面不会自动跑。"
                         f"它的 hook 协议若与 Claude Code 相同（stdin JSON 含 tool_name / tool_input），"
                         f"register-agent 时加 --asset hooks=claude-hooks:<它的项目设置文件> 生成 hook 桥；否则要写适配器"
                         f"（参考 .codex/hook_adapter.py）。接入前按 AGENTS.md 的 hooks 清单自查", key=f"hooks-{cfg['label']}")
            elif spec.get("fallback"):
                rep.info(f"{cfg['label']} {asset}：登记为生成，但项目里没有生成脚本，改为按 AGENTS.md 清单自读")
    return need_generator


def link_user_skills(cfg, rep, dry):
    rel = cfg.get("user_skill_link")
    if not rel or not expand(cfg["home"]).is_dir():
        return
    link, target = expand(rel), HOME / ".claude" / "skills"
    state, actual = link_state(link, target)
    if state == "ok":
        rep.ok(f"{cfg['label']} 用户级 skill：{rel} → ~/.claude/skills")
    elif state in ("missing", "empty"):
        if not dry:
            if state == "empty":
                os.rmdir(link)
            make_link(link, target)
        rep.act(f"{cfg['label']} 用户级 skill：建 junction {rel} → ~/.claude/skills")
    elif state == "wrong":
        rep.warn(f"{rel} 指向 {actual}，未改动")
    else:
        names = sorted(p.name for p in link.iterdir() if not p.name.startswith("."))
        extra = [n for n in names if not (target / n).exists()]
        rep.info(f"{rel} 是 {cfg['label']} 自己的实体目录，保留不动"
                 + (f"；其中 ~/.claude/skills 没有的：{', '.join(extra)}" if extra else ""))


# ---------------------------------------------------------------- 第二步：入口文件

def mode_text(spec, cfg):
    mode = spec["mode"]
    if mode == "source":
        return "源"
    if mode == "link":
        return f"链接 `{spec['path']}`"
    if mode == "native":
        return "直接读"
    if mode == "generator":
        return f"生成（`{cfg['generator']['script']}`）"
    if mode == "claude-hooks":
        return f"hook 桥 `{spec['file']}`"
    if mode == "json-key":
        return f"同步到 `{spec['file']}`"
    if mode == "toml-check":
        return f"手工对齐 `{spec['file']}`"
    return "自读"


def short(text, limit=48):
    text = re.sub(r"\s+", " ", text.strip().strip("'\""))
    return text if len(text) <= limit else text[:limit] + "…"


def describe(path):
    text, _ = read_text(path)
    match = re.search(r"(?m)^description:\s*(.+)$", text) or re.search(r"description:\s*['\"](.+?)['\"]", text) \
        or re.search(r"(?m)^# (.+)$", text)
    return short(match.group(1)) if match else ""


def hook_name(command):
    match = re.search(r"\$CLAUDE_PROJECT_DIR/\.claude/([^\"]+)\"", command)
    if not match:
        return short(command, 30)
    name = re.sub(r"\.(py|ps1)$", "", match.group(1))
    return name.replace("hooks/", "").replace("/scripts/", "/").replace("skills/", "")


def rules_section(project, outside):
    rules = sorted((project / ".claude" / "rules").glob("*.md"))
    if not rules:
        return []
    if all(f".claude/rules/{p.name}" in outside for p in rules):
        return [f"- **rules**：本文件其他段落已有全部 {len(rules)} 条规则的路由表，按那张表读。"]
    resident, scoped = [], []
    for path in rules:
        text, _ = read_text(path)
        paths = re.search(r"(?ms)^---\n.*?^paths:\s*\n((?:\s+-\s+.+\n)+)", text)
        if paths:
            scoped.append((path.name, re.findall(r"-\s+[\"']?([^\"'\n]+)", paths.group(1))))
        else:
            title = re.search(r"(?m)^# (.+)$", text)
            resident.append((path.name, short(title.group(1)) if title else path.stem))
    lines = ["- **rules**：常驻规则在任务触及其主题时先读；按路径触发的规则在编辑或查阅匹配文件前先读。"]
    lines += [f"  - `.claude/rules/{name}`：{title}" for name, title in resident]
    lines += [f"  - `.claude/rules/{name}`：路径 " + " ".join(f"`{p}`" for p in pats) for name, pats in scoped]
    return lines


def routing_sections(project, outside):
    claude = project / ".claude"
    parts = rules_section(project, outside)
    agents = sorted((claude / "agents").glob("*.md"))
    if agents:
        parts.append("- **agents**：要派子代理时，以对应文件正文作为子代理指令；工具不支持子代理就自己按正文执行。")
        parts += [f"  - `.claude/agents/{p.name}`：{describe(p)}" for p in agents]
    commands = sorted((claude / "commands").glob("*.md"))
    if commands:
        parts.append("- **commands**：用户输入 `/<名字>` 或说出同义请求时，读对应文件照做，`$ARGUMENTS` 换成用户给的参数。")
        parts += [f"  - `/{p.stem}`：{describe(p)}" for p in commands]
    workflows = sorted((claude / "workflows").glob("*.js"))
    if workflows:
        parts.append("- **workflows**：Claude Code 的多代理编排脚本，其他工具不能直接运行；要用时读脚本理解步骤，"
                     "手动按序执行，或请用户在 Claude Code 里跑。")
        parts += [f"  - `.claude/workflows/{p.name}`：{describe(p)}" for p in workflows]
    settings = claude / "settings.json"
    if settings.is_file():
        groups = {}
        for event, entries in json.loads(read_text(settings)[0]).get("hooks", {}).items():
            for group in entries:
                key = f"{event}（{group['matcher']}）" if group.get("matcher") else event
                groups.setdefault(key, []).extend(hook_name(h.get("command", "")) for h in group.get("hooks", []))
        if groups:
            parts.append("- **hooks**（`.claude/settings.json`）：Claude Code 自动执行；表中标「生成」「hook 桥」的工具也会自动执行；"
                         "标「自读」的工具在对应时机按脚本开头的说明自查，不能因为没有 hook 就跳过这些约束。")
            parts += [f"  - {key}：" + "、".join(dict.fromkeys(names)) for key, names in groups.items()]
    mcp = project / ".mcp.json"
    if mcp.is_file():
        names = list(json.loads(read_text(mcp)[0] or "{}").get("mcpServers", {}))
        if names:
            parts.append("- **MCP**（`.mcp.json`）：" + "、".join(f"`{n}`" for n in names) + "；表中「自读」的工具按 `.mcp.json` 的定义自行配置。")
    if (claude / "scripts").is_dir() or (claude / "tools").is_dir():
        parts.append("- `.claude/scripts/`、`.claude/tools/` 是被 skill / hook 按路径引用的辅助脚本，在项目根目录下运行即可，不用链接。")
    return parts


def render_project_block(project, cfgs, previous="", outside=""):
    header = "| 工具 | 入口 | " + " | ".join(ASSET_TITLE[a] for a in ASSETS) + " |"
    rows, labels = [], set()
    for cfg in cfgs.values():
        modes = asset_modes(cfg, project)
        rows.append(f"| {cfg['label']} | `{cfg['entry_file']}` | " + " | ".join(mode_text(modes[a], cfg) for a in ASSETS) + " |")
        labels.add(cfg["label"])
    # 别人机器上登记过、本机清单里没有的工具行原样保留，免得不同人跑出来的表来回增删
    for line in previous.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if line.startswith("| ") and len(cells) == len(ASSETS) + 2 and cells[0] not in labels | {"工具"} \
                and not set(cells[0]) <= {"-"}:
            rows.append(line.strip())
            labels.add(cells[0])
    return "\n".join([
        PROJECT_BEGIN,
        "# AI 工具接入约定",
        "",
        "本块由用户级 skill `ai-workspace-init` 生成，随它的模板更新，不要手改。",
        "",
        "- `.claude/` 是本项目 AI 配置的唯一源：skills、rules、agents、commands、workflows、hooks（`.claude/settings.json`）"
        "与 MCP（`.mcp.json`）只在这里维护；`CLAUDE.md` 是项目总规范，任何 AI 工具都要遵守。",
        "- 其他 AI 工具按下表复用，不复制、不另起一套。「链接」是指向 `.claude/` 对应目录的 junction（本机产物，登记在 p4ignore，"
        "不进 depot）；「生成」「hook 桥」「同步」是脚本从 `.claude/` 产出的文件，不手改；「直接读」是工具自己读 `.claude/`；"
        "「自读」按本块末尾的清单自己读取并遵守。",
        "- 经链接路径改到的就是 `.claude/` 里的源文件（P4 受控，改前先 checkout）。不要在链接位置建实体文件；"
        "新增的 skill、规则、命令等一律建在 `.claude/` 下。",
        "- 项目记忆按 P4 server 放在各人的用户目录里，同一 server 下的工作区与各 AI 工具共用一份；"
        "仓库里的任何配置都不写个人绝对路径。",
        "",
        header,
        "|" + "---|" * (len(ASSETS) + 2),
        *rows,
        "",
        "链接缺失（工具里看不到项目内容）时，在本目录执行 `cmd /c mklink /J <链接路径> .claude\\<目录>`"
        "（斜杠换成反斜杠）补建，再重开该工具的会话。",
        "",
        "## 自读清单",
        "",
        *routing_sections(project, outside),
        PROJECT_END,
    ])


def stub_for(name, label):
    if name == "AGENTS.md":
        return "# AGENTS.md\n\n本项目的完整规范见 `CLAUDE.md` 与 `.claude/rules/`，开始任何任务前先读 `CLAUDE.md`。\n\n"
    return f"# {label} 入口\n\n本项目的 AI 规范以 `CLAUDE.md` 与 `AGENTS.md` 为准，开始任何任务前先读这两个文件。\n\n"


def update_project_entries(project, cfgs, invoked, writer, rep):
    previous = outside = ""
    agents_md = project / "AGENTS.md"
    if agents_md.is_file():
        text, _ = read_text(agents_md)
        start, stop = text.find(PROJECT_BEGIN), text.find(PROJECT_END)
        if 0 <= start < stop:
            previous, outside = text[start:stop], text[:start] + text[stop + len(PROJECT_END):]
        else:
            outside = text
    block = render_project_block(project, cfgs, previous, outside)
    targets = {"AGENTS.md": "Codex"}
    for name in invoked:
        cfg = cfgs[name]
        if not cfg.get("source"):
            targets.setdefault(cfg["entry_file"], cfg["label"])
    for name, label in targets.items():
        path = project / name
        if path.is_file():
            text, _ = read_text(path)
            new = upsert_block(text, PROJECT_BEGIN, PROJECT_END, block)
        else:
            new = stub_for(name, label) + block + "\n"
        size = len(encode(new, True))
        if name == "AGENTS.md" and size > AGENTS_MD_LIMIT and not writer.local_only:
            rep.warn(f"AGENTS.md 将有 {size} 字节，超过 Codex 默认读取上限 {AGENTS_MD_LIMIT}（project_doc_max_bytes），超出部分 Codex 看不到")
        try:
            writer.write(path, new, "AI 工具接入约定块")
        except RuntimeError as exc:
            unwritten(rep, name, exc)


# ---------------------------------------------------------------- 第三步：记忆

def slugify(path):
    return re.sub(r"[^A-Za-z0-9]", "-", strip_prefix(path))


def git_common_root(project):
    if not shutil.which("git"):
        return None
    code, out, _ = run(["git", "-C", str(project), "rev-parse", "--path-format=absolute", "--git-common-dir"], timeout=20)
    if code or not out.strip():
        return None
    common = Path(out.strip())
    return common.parent if common.name == ".git" else None


def claude_memory_dir(arg, project, rep):
    if arg:
        return Path(arg)
    root = git_common_root(project) or project
    slug = slugify(root)
    projects = HOME / ".claude" / "projects"
    if projects.is_dir():
        for folder in projects.iterdir():
            if folder.name.lower() == slug.lower() or (len(slug) > 200 and folder.name.lower().startswith(slug[:200].lower())):
                return folder / "memory"
    if len(slug) > 200:
        rep.warn("项目路径太长，推不出 Claude 的项目目录名；在 Claude Code 里运行时用 --claude-memory-dir 传入系统提示里的 memory 路径")
        return None
    return projects / slug / "memory"


def existing_key(mem):
    if mem and is_link(mem):
        actual = Path(strip_prefix(os.readlink(mem)))
        if samepath(actual.parent, SHARED_ROOT):
            return actual.name
    return None


def resolve_key(arg, p4, registry, mem, rep):
    port = p4["port"] if p4 else None
    mapped = registry["ports"].get(port) if port else None
    linked = existing_key(mem)
    if arg:
        key, source = arg, "--key"
        if mapped and mapped != key:
            rep.warn(f"P4PORT {port} 在登记表里对应记忆库 {mapped}，但 --key 指定了 {key}；同一 server 应只对应一个库")
    elif mapped:
        key, source = mapped, "登记表"
    elif linked:
        key, source = linked, "已有 junction"
    elif port:
        key, source = derive_key(port), f"由 P4PORT {port} 推导"
    else:
        sys.exit("不是 P4 工作区，无法按 P4 server 决定记忆库；用 --key <库名> 指定（同一项目的各工作区用同一个名字）")
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", key):
        sys.exit(f"记忆库名 {key!r} 不合法：只用小写字母、数字、. _ -")
    if linked and linked != key:
        rep.warn(f"本项目的 Claude memory 已接到库 {linked}，与 {key} 不一致；先人工确认再处理，本次不改该链接")
    rep.note(f"记忆库：{key}（{source}）" + (f"，P4PORT {port}" if port else ""))
    return key, port


def index_header(key, port):
    scope = f"同一 P4 server（{port}）" if port else f"记忆库 {key}"
    return (f"# Memory Index（{key} 全工作区共享）\n"
            f"> {scope}下的所有工作区与 AI 工具共用本目录。只加载前 200 行 / 25KB：一条一行、≤50 字，同系列并入已有分组行。\n")


def ensure_library(lib, key, port, rep, dry):
    if (lib / "MEMORY.md").is_file() or str(lib) in _PLANNED_LIBS:
        return
    _PLANNED_LIBS.add(str(lib))
    if not dry:
        seed_library(lib, key, port)
    rep.act(f"新建记忆库 {posix(lib)}（两级索引）")


def index_links(text):
    return {m.strip().lstrip("./").lower() for m in re.findall(r"\]\(([^)#\s]+\.md)\)", text)}


def merge_into_library(src, lib, key, port, origin, rep, dry):
    """src 里的条目并进 lib：新文件拷贝，同名同内容跳过，同名不同内容放进冲突区；索引缺的行追加到待归类段。"""
    index = lib / "MEMORY.md"
    fresh = not index.is_file()
    added = same = 0
    conflicts = []
    conflict_dir = MERGE_ROOT / key / "conflicts" / f"{STAMP}-{origin}"
    by_name = {}
    if is_two_level(lib):
        by_name = {p.name.lower(): p for p in lib.rglob("*.md")
                   if p.name not in ("MEMORY.md", TOPIC_INDEX) and not any(x.startswith(".") for x in p.relative_to(lib).parts)}
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(src)
        if rel.as_posix() == "MEMORY.md" and not fresh:
            continue
        dst = by_name.get(path.name.lower(), lib / rel)
        if not dst.exists():
            added += 1
            if not dry:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, dst)
        elif same_content(path, dst):
            same += 1
        else:
            conflicts.append(rel.as_posix())
            if not dry:
                (conflict_dir / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, conflict_dir / rel)
    appended = []
    src_index = src / "MEMORY.md"
    if src_index.is_file() and not fresh:
        src_text, _ = read_text(src_index)
        lib_text, lib_crlf = read_text(index)
        known = index_links(lib_text)
        appended = [line for line in src_text.splitlines()
                    if index_links(line) and not index_links(line) <= known and line.strip().startswith(("-", "*"))]
        if appended and not dry:  # 两级库里这些行会在重建时被收进「待归类」或对应主题
            section = f"## 待归类（合并自 {origin}，{STAMP[:8]}）"
            index.write_bytes(encode(lib_text.rstrip("\n") + "\n\n" + section + "\n" + "\n".join(appended) + "\n", lib_crlf))
    rep.act(f"合并 {origin}：新增 {added}，相同 {same}，冲突 {len(conflicts)}，索引补 {len(appended)} 行")
    if conflicts:
        rep.todo(f"解决 {len(conflicts)} 个同名不同内容的记忆（{', '.join(conflicts[:6])}…）：对照 "
                 f"{posix(conflict_dir)} 与共享库同名文件合并成一份写回共享库，处理完删掉冲突副本；做法见 references/memory-merge.md",
                 key="conflicts")
    if appended and not is_two_level(lib):
        rep.todo(f"MEMORY.md 末尾「待归类」段的 {len(appended)} 行挪进合适分组并压到一行 ≤50 字，然后删掉该段标题", key="unsorted")


def connect_claude_memory(mem, lib, key, port, rep, dry):
    if mem is None:
        return
    state, actual = link_state(mem, lib)
    if state == "ok":
        rep.ok(f"Claude memory 已接入：{mem.parent.name}/memory → {posix(lib)}")
        return
    if state == "wrong":
        rep.warn(f"Claude memory {posix(mem)} 指向 {actual}，不是 {posix(lib)}；未改动")
        return
    if state == "file":
        rep.warn(f"{posix(mem)} 是文件，未改动")
        return
    if state != "real":
        ensure_library(lib, key, port, rep, dry)  # 本项目记忆是实体目录且库还不存在时，由合并把它整份当种子
    if state == "real":
        merge_into_library(mem, lib, key, port, mem.parent.name, rep, dry)
        backup = mem.with_name(f"memory.bak-{STAMP}")
        if not dry:
            os.rename(mem, backup)
        rep.act(f"原 memory 目录改名为 {backup.name}（核对共享库无缺后可删）")
    elif state == "empty" and not dry:
        os.rmdir(mem)
    if not dry:
        make_link(mem, lib)
    rep.act(f"Claude memory：建 junction {mem.parent.name}/memory → {posix(lib)}")


def session_cwd(project_dir):
    """从 Claude 会话记录里取启动目录，用来把项目目录名还原成真实路径。"""
    files = sorted(project_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)[:5]
    for path in files:
        with path.open("rb") as handle:
            head = handle.read(65536).decode("utf-8", "replace")
        for raw in re.findall(r'"cwd"\s*:\s*"((?:[^"\\]|\\.)*)"', head):
            cwd = Path(json.loads('"' + raw + '"'))
            for candidate in [cwd, *cwd.parents]:
                if slugify(candidate).lower() == project_dir.name.lower():
                    return candidate
    return None


def register(registry, key, port, projects, rep):
    """登记本次处理的工作区，并从已接入该库的 Claude 项目目录里还原其他工作区路径。projects 为空时只做还原。"""
    if port:
        registry["ports"][port] = key
    lib = registry["libraries"].setdefault(key, {"workspaces": []})
    known = lib.setdefault("workspaces", [])
    candidates = list(projects or [])
    projects = HOME / ".claude" / "projects"
    if projects.is_dir():
        for folder in projects.iterdir():
            mem = folder / "memory"
            if is_link(mem) and existing_key(mem) == key:
                found = session_cwd(folder)
                if found:
                    candidates.append(found)
    for path in candidates:
        if path.exists() and not any(samepath(path, item) for item in known):
            known.append(posix(path))
    gone = [item for item in known if not Path(item).exists()]
    for item in gone:
        known.remove(item)
    if gone:
        rep.info(f"登记表移除已不存在的工作区：{', '.join(gone)}")
    known.sort(key=str.lower)


def render_memory_block(registry, cfg):
    mem = cfg["memory"]
    link_root = expand(mem["link_root"])
    parts = [MEMORY_BEGIN, "# 共享项目记忆（ai-workspace-init 生成，勿手改）", "",
             "同一 P4 server 下的所有工作区共用一个记忆库，Claude Code、Codex 等 AI 工具读写的是同一个目录。", ""]
    for key, lib in sorted(registry["libraries"].items()):
        ports = sorted(port for port, owner in registry["ports"].items() if owner == key)
        parts += [f"## 记忆库 {key}", ""]
        if ports:
            parts.append("- P4PORT：" + "、".join(f"`{p}`" for p in ports))
        parts.append(f"- 入口：`{posix(link_root / key / 'MEMORY.md')}`（junction，实体在 `{posix(SHARED_ROOT / key)}/`）")
        if lib.get("workspaces"):
            parts.append("- 已登记工作区：" + "、".join(f"`{w}`" for w in lib["workspaces"]))
        if lib.get("hint"):
            parts.append("- 补充：" + lib["hint"])
        parts.append("")
    native = mem.get("native")
    parts += [
        "## 用法", "",
        "- 判定：当前工作目录在某个库的已登记工作区内（含子目录），或在当前目录执行 `p4 set -q P4PORT` 得到该库的 P4PORT，"
        "就用这个库；都不符合时不加载。",
        "- 读（两级索引）：非 trivial 任务开始时先读入口 `MEMORY.md`——里面是常驻条目和主题目录；"
        "再只读与任务相关主题的 `<主题>/_index.md`，最后读用得上的条目。无关主题不读，不要全量加载。",
        "- 写：用户要求记住、或得到以后会话还用得上的结论时，直接写进该库，格式与 Claude 一致——一事一文件，"
        "frontmatter 含 `name` / `description` / `metadata.type`（user / feedback / project / reference）。"
        "文件放进最贴近的主题目录，并在该目录 `_index.md` 加一行；不要往 `MEMORY.md` 加条目行。"
        "先找同主题条目，有就更新、不重复新建；文件 UTF-8 无 BOM。",
        "- 适用范围：P4 client、Editor 绑定、盘符路径、CL 状态、采样结论等只在条目注明的工作区、版本和时间内成立，"
        "用之前核对实时状态。记忆只是上下文，当前指令、项目规范和最新源码优先。",
        f"- {native or '工具自带的原生记忆'}照常由该工具自己维护：不要把它改指到共享库，也不要让自动汇编改写共享库。",
        f"- 入口不可用时直接用实体目录 `{posix(SHARED_ROOT)}/<库名>/`；两者都不可用就报告缺失，不新建替代库。",
        MEMORY_END,
    ]
    return "\n".join(parts)


def connect_agent_memory(cfg, key, registry, rep, dry):
    mem = cfg.get("memory") or {}
    if mem.get("mode") == "manual":
        rep.todo(f"{cfg['label']} 记忆共享需手工配置：{mem['note']}")
        return
    if mem.get("mode") != "entry-block":
        return
    if not expand(cfg["home"]).is_dir():
        rep.info(f"{cfg['label']} 未安装（{cfg['home']} 不存在），跳过记忆接入")
        return
    lib = SHARED_ROOT / key
    link = expand(mem["link_root"]) / key
    state, actual = link_state(link, lib)
    if state == "ok":
        rep.ok(f"{cfg['label']} 记忆入口：{mem['link_root']}/{key} → 共享库")
    elif state in ("missing", "empty"):
        if not dry:
            if state == "empty":
                os.rmdir(link)
            make_link(link, lib)
        rep.act(f"{cfg['label']} 记忆入口：建 junction {mem['link_root']}/{key} → {posix(lib)}")
    else:
        rep.warn(f"{posix(link)} 已存在且不是指向共享库的链接（{state} {actual or ''}），未改动")
    entry = expand(mem["entry"])
    text, crlf = read_text(entry) if entry.is_file() else ("", True)
    block = render_memory_block(registry, cfg)
    legacy = [m for m in LEGACY_MEMORY_BLOCK.finditer(text) if m.group(1) in registry["libraries"]]
    if MEMORY_BEGIN in text:
        new = upsert_block(text, MEMORY_BEGIN, MEMORY_END, block)
    elif legacy:
        first = legacy[0]
        new = text[:first.start()] + block + "\n" + text[first.end():]
    else:
        new = upsert_block(text, MEMORY_BEGIN, MEMORY_END, block)
    for match in legacy[1:] if MEMORY_BEGIN not in text else legacy:
        new = new.replace(match.group(0), "")
    if new == text:
        rep.ok(f"{cfg['label']} 入口 {mem['entry']} 的共享记忆说明已是最新")
        return
    if not dry:
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_bytes(encode(new, crlf))
    migrated = f"，替换旧块 {', '.join(m.group(1) + '-shared-memory' for m in legacy)}" if legacy else ""
    rep.act(f"{cfg['label']} 入口 {mem['entry']}：写共享记忆说明{migrated}")


# ---------------------------------------------------------------- 第四步：生成器与体检

def ensure_generator_templates(project, cfg, writer, rep):
    """若 generator 配了 template_dir / template_files，当项目内缺对应脚本时从本 skill 模板自动部署（已有文件不覆盖）；返回是否部署了新文件。"""
    gen = cfg.get("generator") or {}
    t_dir = gen.get("template_dir")
    t_files = gen.get("template_files") or {}
    if not t_dir or not t_files:
        return False
    src_root = SKILL_DIR / t_dir
    if not src_root.is_dir():
        return False
    seeded = False
    for src_rel, dst_rel in t_files.items():
        src_path = src_root / src_rel
        dst_path = project / dst_rel
        if not src_path.is_file() or dst_path.is_file():
            continue
        text, _ = read_text(src_path)
        try:
            if writer.write(dst_path, text, f"{cfg['label']} 适配器模板"):
                seeded = True
        except RuntimeError as exc:
            unwritten(rep, dst_rel, exc)
    return seeded


def run_generator(project, cfg, writer, rep, regen, dry):
    gen = cfg.get("generator")
    if not gen:
        return
    seeded = ensure_generator_templates(project, cfg, writer, rep)
    script = project / gen["script"]
    if not script.is_file():
        if seeded and dry:
            rep.act(f"运行 {gen['script']} 生成 {cfg['label']} 配置")
        return
    code, out, err = run([sys.executable, "-X", "utf8", str(script), *gen["check_args"]], cwd=project, timeout=180)
    stale = re.findall(r"^Stale: (.+?)\s*$", out, re.M)
    if code == 0:
        rep.ok(f"{gen['script']} 生成物是最新的")
        return
    if not stale:
        rep.warn(f"{gen['script']} --check 失败：{(err or out).strip()[-400:]}")
        return
    if writer.local_only:
        exc = writer.deferred()
        rep.defer(f"{gen['script']} 的生成物与源不一致（{', '.join(stale)}）：{exc}", f"{gen['script']} 的生成物", exc.kind)
        return
    if not regen and not seeded:
        rep.todo(f"{gen['script']} 生成物过期（{', '.join(stale)}）：加 --regen 重跑本命令，会先 checkout 再重新生成，放进同一个 CL")
        return
    if dry:
        rep.act(f"重新生成 {', '.join(stale)}")
        return
    for name in stale:
        if (project / name).is_file():
            writer.checkout_only(project / name)
    code, out, err = run([sys.executable, "-X", "utf8", str(script), *gen["apply_args"]], cwd=project, timeout=300)
    if code:
        rep.warn(f"{gen['script']} 执行失败：{(err or out).strip()[-400:]}")
    else:
        for name in stale:
            target = project / name
            if writer.p4 and target.is_file():
                writer.open(target, "add")
        rep.act(f"重新生成 {', '.join(stale)}")


def index_size(path):
    data = path.read_bytes()
    text = data.decode("utf-8-sig").replace("\r\n", "\n")
    return text, text.count("\n") + (0 if text.endswith("\n") else 1), len(data)


def library_health(lib, key, workspaces, rep):
    index = lib / "MEMORY.md"
    if not index.is_file():
        return
    script = posix(Path(__file__))
    text, lines, size = index_size(index)
    two_level = is_two_level(lib)
    if lines > INDEX_MAX_LINES or size > INDEX_MAX_BYTES:
        rep.warn(f"{key}/MEMORY.md {lines} 行 / {size} 字节，超过加载上限（{INDEX_MAX_LINES} 行 / 约 25KB），超出部分进不了上下文")
        rep.todo((f"一级索引仍超限：把常驻主题里不必每次都看的条目挪到普通主题，或在 `_index.md` 把 pinned 改成 false" if two_level else
                  f"{key} 改成两级索引：python -X utf8 \"{script}\" memory-index --key {key} --migrate --plan 先预演，"
                  f"再去掉 --plan 执行；分组→主题的映射可用 --map 指定，见 references/memory-merge.md"), key="index-budget")
    else:
        rep.ok(f"{key}/MEMORY.md {lines} 行 / {size} 字节，在加载上限内")
    if two_level:
        for folder in topic_dirs(lib):
            _, t_lines, t_size = index_size(folder / TOPIC_INDEX)
            if t_lines > INDEX_MAX_LINES or t_size > INDEX_MAX_BYTES:
                rep.todo(f"二级索引 {folder.name}/{TOPIC_INDEX} 有 {t_lines} 行 / {t_size} 字节，太长了：按子主题拆成几个目录")
        roots = root_entries(lib)
        if roots:
            rep.todo(f"{len(roots)} 个条目还在 {key} 根目录（{', '.join(p.name for p in roots[:6])}…）：挪进合适的主题目录"
                     f"（没有合适的就新建目录 + `_index.md`），再跑 memory-index", key="unsorted")
        seen = {}
        for path in lib.rglob("*.md"):
            parts = path.relative_to(lib).parts
            if path.name in ("MEMORY.md", TOPIC_INDEX) or any(p.startswith(".") for p in parts):
                continue
            seen.setdefault(path.name.lower(), []).append(posix(path.relative_to(lib)))
        dups = {name: paths for name, paths in seen.items() if len(paths) > 1}
        if dups:
            rep.warn(f"同名条目出现在多个位置（多半是旧会话按扁平路径又写了一份）：" +
                     "；".join(" / ".join(p) for p in list(dups.values())[:4]))
            rep.todo("同名条目合并成一份放进主题目录，删掉另一份，再跑 memory-index", key="dups")
    else:
        links = index_links(text)
        files = {posix(p.relative_to(lib)).lower() for p in lib.rglob("*.md")
                 if p.name != "MEMORY.md" and not any(part.startswith(".") for part in p.relative_to(lib).parts)}
        missing = sorted(links - files)
        orphans = sorted(files - links)
        if missing:
            rep.warn(f"索引里有 {len(missing)} 个链接指向不存在的文件：{', '.join(missing[:8])}")
        if orphans:
            rep.todo(f"{len(orphans)} 个记忆文件没进索引（{', '.join(orphans[:8])}…）：补索引行，或确认过期后删掉")
        if "## 待归类" in text:
            rep.todo(f"{key}/MEMORY.md 还有「待归类」段，挪进合适分组并压到一行 ≤50 字，然后删掉该段标题", key="unsorted")
    conflict_root = MERGE_ROOT / key / "conflicts"
    leftovers = [p for p in conflict_root.rglob("*") if p.is_file()] if conflict_root.is_dir() else []
    if leftovers:
        rep.todo(f"{posix(conflict_root)} 里还有 {len(leftovers)} 个未处理的冲突副本：与共享库同名文件合并后删掉副本，"
                 f"做法见 references/memory-merge.md", key="conflicts")
    pending = codex_pending(key, workspaces)
    if pending:
        rep.todo(f"Codex 原生记忆里有 {len(pending)} 段可能属于 {key} 还没并进共享库："
                 f"python -X utf8 \"{script}\" import-candidates --key {key}")


# ---------------------------------------------------------------- 记忆库两级索引

# 一级 MEMORY.md 每次会话自动加载：只放常驻条目与主题目录表；二级 <主题>/_index.md 按需读取。
# 主题目录由文件夹决定，二级索引由文件夹内容 + 各条目 frontmatter 驱动：缺行自动补、悬空行自动删，手写的行与分组保留。
TOPIC_INDEX = "_index.md"
PROTECTED_DIRS = {".git", "team", "agents"}  # Claude Code 保护或另有用途的子目录，不当主题
LINK_RE = re.compile(r"\]\(([^)\s#]+\.md)\)")


def frontmatter_fields(text):
    match = re.match(r"---\n(.*?)\n---\n?", text, re.S)
    fields = {}
    if match:
        for line in match.group(1).splitlines():
            pair = re.match(r"\s*([\w-]+):\s*(.*)$", line)
            if pair and pair.group(2):
                fields.setdefault(pair.group(1), pair.group(2).strip().strip("'\""))
    return fields, text[match.end():] if match else text


def topic_dirs(lib):
    if not lib.is_dir():
        return []
    return sorted(d for d in lib.iterdir() if d.is_dir() and not d.name.startswith((".", "_"))
                  and d.name not in PROTECTED_DIRS and (d / TOPIC_INDEX).is_file())


def is_two_level(lib):
    return bool(topic_dirs(lib))


def entry_files(folder):
    return sorted(p for p in folder.rglob("*.md") if p.name != TOPIC_INDEX
                  and not any(part.startswith(".") for part in p.relative_to(folder).parts))


def root_entries(lib):
    return sorted(p for p in lib.glob("*.md") if p.name != "MEMORY.md")


def norm(path):
    return os.path.normcase(os.path.abspath(str(path)))


def link_targets(line):
    return [t for t in LINK_RE.findall(line) if "://" not in t]


def entry_line(path, base):
    fields, body = frontmatter_fields(read_text(path)[0])
    desc = fields.get("description") or next((l.strip() for l in body.splitlines() if l.strip() and not l.startswith("#")), "")
    return f"- [{fields.get('name') or path.stem}]({posix(os.path.relpath(path, base))}) — {short(desc, 70)}"


def relink(line, old_base, new_base):
    """把行里相对 old_base 的链接改成相对 new_base。"""
    return LINK_RE.sub(lambda m: "](" + posix(os.path.relpath(old_base / m.group(1), new_base)) + ")"
                       if "://" not in m.group(1) else m.group(0), line)


def topic_meta(folder):
    fields, body = frontmatter_fields(read_text(folder / TOPIC_INDEX)[0])
    heading = re.search(r"(?m)^# (.+)$", body)
    return {"dir": folder.name, "title": fields.get("title") or (heading.group(1).strip() if heading else folder.name),
            "when": fields.get("when", ""), "pinned": fields.get("pinned", "").lower() == "true",
            "count": len(entry_files(folder))}


def index_text(spec, lines):
    title, when = spec["title"], spec.get("when", "")
    head = ["---", f"name: index-{spec['dir']}", f"description: 主题索引：{title}" + (f"——{when}" if when else ""),
            f"title: {title}", f"when: {when}", f"pinned: {'true' if spec.get('pinned') else 'false'}", "---",
            f"# {title}", ""]
    if when:
        head += [when, ""]
    return "\n".join(head + lines).rstrip("\n") + "\n"


def rebuild_topic(folder, dry):
    """删掉指向不存在文件的行，给没被索引的文件补一行；返回 (删的行数, 补的行数)。"""
    path = folder / TOPIC_INDEX
    text, crlf = read_text(path)
    kept, linked, dropped = [], set(), 0
    for line in text.split("\n"):
        targets = link_targets(line)
        if targets:
            alive = [t for t in targets if (folder / t).is_file()]
            if not alive:
                dropped += 1
                continue
            linked.update(norm(folder / t) for t in alive)
        kept.append(line)
    missing = [p for p in entry_files(folder) if norm(p) not in linked]
    body = "\n".join(kept).rstrip("\n") + "\n" + "".join(entry_line(p, folder) + "\n" for p in missing)
    if body != text and not dry:
        path.write_bytes(encode(body, crlf))
    return dropped, len(missing)


def harvest_level1(lib, dry):
    """会话按旧习惯写进 MEMORY.md 的条目行：指向主题目录里文件的，挪进该主题的 _index.md；指向根目录文件的，留给「待归类」。"""
    index = lib / "MEMORY.md"
    if not index.is_file():
        return {}, 0
    text, _ = read_text(index)
    topics = {norm(d): d for d in topic_dirs(lib)}
    inbox_lines, moved = {}, 0
    indexed = {}
    for line in text.splitlines():
        if not line.lstrip().startswith(("- ", "* ")):
            continue
        for target in link_targets(line):
            path = lib / target
            if not path.is_file():
                continue
            if norm(path.parent) == norm(lib):
                inbox_lines.setdefault(norm(path), line)
                continue
            folder = next((d for key, d in topics.items() if norm(path).startswith(key + os.sep)), None)
            if folder is None:
                continue
            if folder not in indexed:
                indexed[folder] = {norm(folder / t) for t in LINK_RE.findall(read_text(folder / TOPIC_INDEX)[0])}
            if norm(path) not in indexed[folder]:
                indexed[folder].add(norm(path))
                moved += 1
                if not dry:
                    idx = folder / TOPIC_INDEX
                    old, crlf = read_text(idx)
                    idx.write_bytes(encode(old.rstrip("\n") + "\n" + relink(line, lib, folder).strip() + "\n", crlf))
    return inbox_lines, moved


def level1_text(lib, key, port, inbox_lines):
    scope = f"同一 P4 server（`{port}`）下的所有工作区" if port else "使用本库的所有工作区"
    parts = [f"# Memory Index（{key}）",
             f"> {scope}与 AI 工具共用本目录。**两级索引**：本文件只放常驻条目和主题目录，条目都在主题子目录里。",
             "> 读：按「主题目录」挑与当前任务相关的主题，读它的 `_index.md`，再只读用得上的条目；无关主题不读。",
             "> 写：新条目放进最贴近的主题目录（frontmatter 照旧），并在该目录 `_index.md` 加一行；**不要在本文件加条目行**。"
             "没有合适主题就放在本目录根下，会列进「待归类」。",
             f"> 本文件由 `ai_init.py memory-index --key {key}` 生成；主题的标题、说明、是否常驻改各 `_index.md` 的 frontmatter。", ""]
    metas = [topic_meta(d) for d in topic_dirs(lib)]
    for meta in metas:
        if not meta["pinned"]:
            continue
        folder = lib / meta["dir"]
        lines = [relink(l, folder, lib) for l in read_text(folder / TOPIC_INDEX)[0].splitlines()
                 if l.lstrip().startswith(("- ", "* "))]
        parts += [f"## {meta['title']}（常驻）", *lines, ""]
    parts += ["## 主题目录", "", "| 主题 | 什么时候读 | 条目 |", "|---|---|---|"]
    parts += [f"| [{m['title']}]({m['dir']}/{TOPIC_INDEX}) | {m['when']} | {m['count']} |" for m in metas if not m["pinned"]]
    roots = root_entries(lib)
    if roots:
        parts += ["", "## 待归类（还在根目录，整理时挪进主题目录）"]
        parts += [inbox_lines.get(norm(p)) or entry_line(p, lib) for p in roots]
    return "\n".join(parts).rstrip("\n") + "\n"


def rebuild_library(lib, key, port, rep, dry):
    if not is_two_level(lib):
        return
    inbox_lines, harvested = harvest_level1(lib, dry)
    dropped = added = 0
    for folder in topic_dirs(lib):
        d, a = rebuild_topic(folder, dry)
        dropped, added = dropped + d, added + a
    index = lib / "MEMORY.md"
    old, crlf = read_text(index) if index.is_file() else ("", False)
    new = level1_text(lib, key, port, inbox_lines)
    if harvested or dropped or added or new != old:
        if not dry:
            index.write_bytes(encode(new, crlf))
        rep.act(f"{key} 两级索引：MEMORY.md 里的条目行归位 {harvested}，二级索引补 {added} 行、删悬空 {dropped} 行，重建 MEMORY.md")
    else:
        rep.ok(f"{key} 两级索引已是最新")


def auto_topic(title, idx):
    words = re.findall(r"[A-Za-z0-9]+", title)
    return {"dir": "-".join(words).lower()[:30] or f"topic-{idx + 1}", "title": title, "when": "", "pinned": False}


def migrate_library(lib, key, port, mapping, rep, dry):
    """扁平 MEMORY.md → 两级：每个「## 分组」成为一个主题目录，条目文件移进去，原索引行（含手写的钩子与合并行）保留。"""
    if is_two_level(lib):
        rep.ok(f"{key} 已是两级索引，不用迁移")
        return
    index = lib / "MEMORY.md"
    text, _ = read_text(index)
    chunks = re.split(r"(?m)^## (.+)$", text)
    sections = list(zip(chunks[1::2], chunks[2::2]))
    # 第一个分组之前的条目行、以及「待归类」段：文件留在根目录，原行保留到一级索引的「待归类」
    inbox = {}
    for body in [chunks[0]] + [b for t, b in sections if t.strip().startswith("待归类")]:
        for line in body.splitlines():
            for target in link_targets(line):
                if line.lstrip().startswith(("- ", "* ")) and (lib / target).is_file():
                    inbox.setdefault(norm(lib / target), line)
    sections = [(t, b) for t, b in sections if not t.strip().startswith("待归类")]
    backup = SHARED_ROOT / ".backup" / f"{key}-{STAMP}"
    moved, plans, used = {}, [], set()
    if not sections:
        rep.info(f"{key}/MEMORY.md 没有可当主题的「## 分组」，按新库建默认主题，条目都先进「待归类」")
        plans = [(lib / spec["dir"], spec, []) for spec in DEFAULT_TOPICS]
    for idx, (title, body) in enumerate(sections):
        title = title.strip()
        spec = dict(mapping.get(title) or auto_topic(title, idx))
        spec.setdefault("title", title)
        while spec["dir"] in used:
            spec["dir"] += "-2"
        used.add(spec["dir"])
        folder = lib / spec["dir"]

        def fix(match):
            source = lib / match.group(1)
            if "://" in match.group(1) or not (source.is_file() or norm(source) in moved):
                return match.group(0)
            if norm(source) not in moved:
                if norm(source.parent) != norm(lib):
                    return match.group(0)
                moved[norm(source)] = (source, folder / source.name)
            return "](" + posix(os.path.relpath(moved[norm(source)][1], folder)) + ")"

        lines = [LINK_RE.sub(fix, line) for line in body.splitlines() if line.strip()]
        plans.append((folder, spec, lines))
    orphans = [p for p in root_entries(lib) if norm(p) not in moved]
    rep.act(f"{key} 迁移为两级索引：{len(plans)} 个主题，移动 {len(moved)} 个条目，{len(orphans)} 个没进过索引的留在根目录待归类；"
            f"迁移前整库备份到 {posix(backup)}")
    for folder, spec, lines in plans:
        rep.info(f"  主题 {spec['dir']}/ ← 「{spec['title']}」{'（常驻）' if spec.get('pinned') else ''}，{len(lines)} 行")
    if dry:
        return
    shutil.copytree(lib, backup, symlinks=True)
    for source, target in moved.values():
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(source, target)
    for folder, spec, lines in plans:
        folder.mkdir(exist_ok=True)
        (folder / TOPIC_INDEX).write_bytes(encode(index_text(spec, lines), False))
    # 先写新一级（带上原「待归类」行），避免旧的扁平行在重建时被当成需要归位的行
    index.write_bytes(encode(level1_text(lib, key, port, inbox), False))
    rebuild_library(lib, key, port, rep, dry)


DEFAULT_TOPICS = ({"dir": "decisions", "title": "用户裁决 / 工作方式", "when": "任何任务都适用的用户偏好与裁决", "pinned": True},
                  {"dir": "general", "title": "通用", "when": "暂时归不进其他主题的项目经验", "pinned": False})


def seed_library(lib, key, port):
    """新库直接按两级建：一个常驻的「用户裁决」主题 + 一个通用主题。"""
    lib.mkdir(parents=True, exist_ok=True)
    for spec in DEFAULT_TOPICS:
        (lib / spec["dir"]).mkdir(exist_ok=True)
        (lib / spec["dir"] / TOPIC_INDEX).write_bytes(encode(index_text(spec, []), False))
    (lib / "MEMORY.md").write_bytes(encode(level1_text(lib, key, port, {}), False))


def cmd_memory_index(args):
    rep = Report(args.plan)
    lib = SHARED_ROOT / args.key
    if not (lib / "MEMORY.md").is_file():
        print(f"记忆库 {args.key} 不存在：{posix(lib)}")
        return 1
    registry = load_registry()
    register(registry, args.key, None, None, Report(True))  # 只在内存里补全工作区，不写登记表
    port = next((p for p, k in registry["ports"].items() if k == args.key), None)
    if not port:
        probe = p4_probe(Path.cwd())
        if probe and registry["ports"].get(probe["port"], derive_key(probe["port"])) == args.key:
            port = probe["port"]
    if args.migrate:
        mapping = json.loads(Path(args.map).read_text(encoding="utf-8")) if args.map else {}
        migrate_library(lib, args.key, port, mapping, rep, args.plan)
    elif not is_two_level(lib):
        rep.todo(f"{args.key} 还是扁平索引：加 --migrate（可配 --map <分组→主题.json>）迁移成两级")
    else:
        rebuild_library(lib, args.key, port, rep, args.plan)
    if not args.plan or not args.migrate:
        library_health(lib, args.key, registry["libraries"][args.key]["workspaces"], rep)
    rep.emit()
    return 0


# ---------------------------------------------------------------- Codex 原生记忆导入

def codex_items():
    mem = HOME / ".codex" / "memories"
    items = []
    index = mem / "MEMORY.md"
    if index.is_file():
        text, _ = read_text(index)
        for part in re.split(r"(?m)^(?=# Task Group: )", text):
            if part.strip():
                title = re.match(r"# Task Group: (.+)", part)
                items.append(("memory", "MEMORY.md", title.group(1).strip() if title else "（前言）", part))
    notes = mem / "extensions" / "ad_hoc" / "notes"
    for path in sorted(notes.glob("*.md")) if notes.is_dir() else []:
        text, _ = read_text(path)
        heading = re.search(r"(?m)^#+ (.+)$", text)
        items.append(("note", posix(path.relative_to(mem)), heading.group(1).strip() if heading else path.stem, text))
    skills = mem / "skills"
    for folder in sorted(skills.iterdir()) if skills.is_dir() else []:
        if folder.is_dir():
            text = "\n\n".join(f"<!-- {posix(p.relative_to(mem))} -->\n" + read_text(p)[0] for p in sorted(folder.rglob("*.md")))
            items.append(("skill", posix(folder.relative_to(mem)), folder.name, text))
    result = []
    for kind, source, title, text in items:
        if not text.strip():
            continue
        ident = hashlib.sha1(f"{kind}|{source}|{text}".encode("utf-8")).hexdigest()[:10]
        cwds = [strip_prefix(c.rstrip("`'\".,;)")) for c in re.findall(r"cwd[=:]\s*`?((?:\\\\\?\\)?[A-Za-z]:[^\s;,`)]+)", text)]
        result.append({"id": ident, "kind": kind, "source": source, "title": title, "text": text, "cwds": cwds})
    return result


def codex_scope(item, workspaces):
    if not item["cwds"]:
        return "unknown"
    hit = any(is_under(c, w) or is_under(w, c) for c in item["cwds"] for w in workspaces)
    return "match" if hit else "other"


def import_state(key):
    path = MERGE_ROOT / key / "codex-import.json"
    return path, (json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {})


def codex_pending(key, workspaces, include_other=False):
    _, state = import_state(key)
    pending = []
    for item in codex_items():
        if item["id"] in state:
            continue
        item["scope"] = codex_scope(item, workspaces)
        if item["scope"] != "other" or include_other:
            pending.append(item)
    return pending


def cmd_import_candidates(args):
    registry = load_registry()
    register(registry, args.key, None, None, Report(True))  # 只在内存里补全工作区，不写登记表
    workspaces = registry["libraries"][args.key]["workspaces"]
    if args.show:
        for item in codex_items():
            if item["id"] == args.show:
                print(item["text"])
                return 0
        print(f"找不到 {args.show}")
        return 1
    pending = codex_pending(args.key, workspaces, args.all)
    if not pending:
        print(f"没有待处理的 Codex 记忆（库 {args.key}）。")
        return 0
    print(f"库 {args.key} 待处理的 Codex 原生记忆 {len(pending)} 段（scope：match=工作区匹配，unknown=没写工作区）：")
    for item in pending:
        print(f"  {item['id']}  [{item['kind']}/{item['scope']}]  {item['source']} :: {item['title']}  ({len(item['text'])} 字)")
    print("\n逐段 --show <id> 看全文，提炼后写进共享库，再 mark-imported 记下结论。")
    return 0


def cmd_mark_imported(args):
    path, state = import_state(args.key)
    known = {item["id"]: item for item in codex_items()}
    for ident in args.ids:
        if ident not in known:
            print(f"跳过 {ident}：当前 Codex 记忆里没有这一段（内容变了会换 id）")
            continue
        item = known[ident]
        state[ident] = {"source": item["source"], "title": item["title"], "decision": args.decision,
                        "note": args.note or "", "at": datetime.datetime.now().isoformat(timespec="seconds")}
        print(f"已记录 {ident} → {args.decision}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encode(json.dumps(state, ensure_ascii=False, indent=2) + "\n", True))
    return 0


# ---------------------------------------------------------------- 登记新工具

def cmd_register_agent(args):
    path = SKILL_DIR / "agents.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    name = args.name.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        print(f"工具名 {name!r} 不合法：只用小写字母、数字、_ -")
        return 1
    old = data["agents"].get(name, {})
    if old.get("verified") and not args.force:
        print(f"{name} 是已实测的条目，改它要加 --force")
        return 1
    home = args.home or old.get("home")
    if not home:
        print("缺 --home（工具的用户级目录，如 ~/.zcode）")
        return 1
    if not home.startswith("~/"):
        print("--home 用 ~/ 开头的写法，清单里不写个人绝对路径")
        return 1
    assets = dict(old.get("assets", {}))
    specs = list(args.asset or [])
    specs += [f"skills=link:{rel}" for rel in args.skill_link or []]
    if args.native_claude_skills:
        specs.append("skills=native")
    generator = old.get("generator")
    for raw in specs:
        match = re.fullmatch(r"(\w+)=([\w-]+)(?::(.+))?", raw.strip())
        if not match or match.group(1) not in ASSETS or match.group(2) not in MODES - {"source"}:
            print(f"--asset {raw!r} 格式不对：<资产>=<方式>[:<值>]，资产取 {', '.join(ASSETS)}，"
                  f"方式取 {', '.join(sorted(MODES - {'source'}))}")
            return 1
        asset, mode, value = match.groups()
        spec = {"mode": mode}
        if mode in ("link", "claude-hooks", "json-key", "toml-check") and not value:
            print(f"--asset {raw!r} 缺路径（{mode}:<项目内路径>）")
            return 1
        if mode == "link":
            if asset not in LINKABLE:
                print(f"{asset} 不是目录，不能 link；可用 {', '.join(sorted(LINKABLE))}")
                return 1
            spec["path"] = value
        elif mode == "json-key":
            spec["file"], _, key = value.partition("#")
            spec["key"] = key or "mcpServers"
        elif mode in ("claude-hooks", "toml-check"):
            spec["file"] = value
        elif mode == "generator":
            if value:
                generator = {"script": value, "check_args": ["--check"], "apply_args": []}
            if not generator:
                print("generator 方式要给生成脚本：--asset rules=generator:<项目内脚本路径>")
                return 1
        assets[asset] = spec
    if args.tool_map or args.event_map:
        hooks = assets.get("hooks", {})
        if hooks.get("mode") != "claude-hooks":
            print("--tool-map / --event-map 只配合 --asset hooks=claude-hooks:<文件> 使用")
            return 1
        hooks["tool_map"] = dict(item.split("=", 1) for item in args.tool_map or [])
        hooks["event_map"] = dict(item.split("=", 1) for item in args.event_map or [])
    entry = {
        "label": args.label or old.get("label") or name,
        "verified": False,
        "added": f"{datetime.date.today().isoformat()} register-agent",
        "env": args.env or old.get("env", []),
        "home": home,
        "assets": assets,
        "entry_file": args.entry_file or old.get("entry_file") or "AGENTS.md",
        "user_skill_link": args.user_skill_link or old.get("user_skill_link"),
    }
    if generator:
        entry["generator"] = generator
    if args.conflict_dir:
        entry["conflict_dirs"] = args.conflict_dir
    if args.user_entry:
        entry["memory"] = {"mode": "entry-block", "link_root": home.rstrip("/") + "/shared-memory",
                           "entry": args.user_entry, "native": args.native_memory or f"{entry['label']} 自带的记忆"}
    elif old.get("memory"):
        entry["memory"] = old["memory"]
    else:
        entry["memory"] = {"mode": "manual", "note": f"{entry['label']} 的用户级全局指令文件未登记：查明后用 register-agent --user-entry 补上"}
    if args.after:
        entry["after"] = args.after
    rels = list(entry.get("conflict_dirs", [])) + [spec.get("path") or spec.get("file") for spec in assets.values()]
    rels += [generator["script"]] if generator else []
    for rel in filter(None, rels):
        if rel.startswith(("/", "~")) or ":" in rel or ".." in Path(rel).parts:
            print(f"{rel!r} 必须是项目内的相对路径")
            return 1
    data["agents"][name] = entry
    path.write_bytes(encode(json.dumps(data, ensure_ascii=False, indent=2) + "\n", True))
    print(f"已登记 {name}：")
    print(json.dumps(entry, ensure_ascii=False, indent=2))
    print(f"\n下一步：python -X utf8 \"{posix(Path(__file__))}\" plan --agent {name}")
    return 0


# ---------------------------------------------------------------- 主流程

def cmd_workspaces(args):
    """只读：当前项目是不是 P4 工作区；是的话列出本机同一 P4 server 的全部工作区，供决定初始化范围。"""
    project, note = find_project(Path(args.project or os.getcwd()))
    if note:
        print("[WARN] " + note)
    print(f"项目目录：{posix(project)}")
    p4 = p4_probe(project)
    if not p4:
        print("P4：否（不是 P4 工作区，或本机没有 p4 命令）。只初始化当前工作区，不用问范围；"
              "同一项目另有工作区要一起做时用 --workspace <项目目录> 指定。")
        return 0
    registry = load_registry()
    key = args.key or registry["ports"].get(p4["port"]) or derive_key(p4["port"])
    found, skipped, ok = discover_workspaces(project, p4, registry, key)
    known = registry["libraries"].get(key, {}).get("workspaces", [])
    print(f"P4：是（server {p4['port']}，client {p4['client']}，记忆库 {key}）")
    if not ok:
        print("[WARN] p4 clients 没查成（未登录或连不上 server），下面只有登记表里的工作区；p4 login 后重跑")
    print(f"本机同一 P4 server 的工作区 {len(found)} 个（* 是当前工作区）：")
    for ws in found:
        client = f"client {ws['client']}" if ws["client"] else "client 未知（取自登记表）"
        stream = f"，{ws['stream']}" if ws["stream"] else ""
        state = "已登记" if any(samepath(ws["project"], item) for item in known) else "未登记"
        print(f"  {'*' if ws['current'] else ' '} {posix(ws['project'])}  [{client}{stream}]  {state}")
    left = "，".join(f"{reason} {count} 个" for reason, count in skipped.items() if count)
    if left:
        print(f"没纳入的 client：{left}。")
    if len(found) > 1:
        print(f"范围要先问用户：全部初始化（{len(found)} 个，plan / apply / check 加 --all）还是只初始化当前工作区（不加）。")
    else:
        print("本机只有当前这一个工作区，不用问范围。")
    return 0


def other_workspaces(args, project, p4, registry, key, rep):
    """--all：本机同一 P4 server 的其他工作区；--workspace：显式指定的项目目录。不含当前工作区。"""
    targets, clients = [], []

    def add(path, client):
        if not samepath(path, project) and not any(samepath(path, item["project"]) for item in targets):
            targets.append({"project": path, "client": client})

    if p4:
        found, _, ok = discover_workspaces(project, p4, registry, key)
        clients = found[1:]
        if args.all:
            if not ok:
                rep.warn("p4 clients 没查成（未登录或连不上 server），其他工作区只取到登记表里的；p4 login 后重跑")
            for ws in clients:
                add(ws["project"], ws["client"])
    for raw in args.workspace or []:
        if not Path(raw).is_dir():
            rep.warn(f"--workspace {raw} 不是目录，跳过")
            continue
        path, _ = find_project(Path(raw))
        add(path, next((ws["client"] for ws in clients if samepath(ws["project"], path)), None))
    rep.info(f"范围：当前工作区 + 另外 {len(targets)} 个工作区。别的工作区只建本机的链接、接入记忆和登记；"
             f"P4 受控文件不在那边改，有差异记 [SYNC]")
    return targets


def workspace_assets(args, dry, cfgs, invoked, registry, ws, primary):
    """一个工作区内的第一段：资产复用、入口文件、Claude 记忆接入。做完在 ws 里记下 key / port / writer / generators。"""
    rep, project, p4 = ws["rep"], ws["project"], ws["p4"]
    labels = "、".join(cfgs[name]["label"] for name in invoked)
    writer = ProjectWriter(project, None if args.no_p4 else p4, dry, rep, args.cl if primary else None,
                           f"AI 工作区初始化（{labels} 发起）：入口文件写 AI 工具接入约定、复用 .claude 配置（ai-workspace-init）",
                           local_only=not primary, foreign=ws.get("foreign", ""))
    mem = claude_memory_dir(args.claude_memory_dir if primary else None, project, rep)
    # --workspace 带上的非 P4 工作区没有 server 可查：跟当前工作区用同一个库
    key, port = resolve_key(args.key or (None if p4 or primary else ws["expect"]), p4, registry, mem, rep)
    if not primary and key != ws["expect"]:
        rep.warn(f"这个工作区属于记忆库 {key}，不是本次的 {ws['expect']}（不同的 P4 server）；跳过，到该工作区里单独跑本 skill")
        return

    scan_whole_dir_links(project, cfgs, rep)
    generators = []
    for name in invoked:
        if apply_assets(project, cfgs[name], writer, rep, dry):
            generators.append(name)
        if primary:
            link_user_skills(cfgs[name], rep, dry)  # 用户级，只做一次
    update_project_entries(project, cfgs, invoked, writer, rep)

    lib = SHARED_ROOT / key
    if existing_key(mem) in (None, key):
        connect_claude_memory(mem, lib, key, port, rep, dry)  # 先于 ensure_library：库不存在时用本项目记忆做种子
    ensure_library(lib, key, port, rep, dry)
    ws.update(key=key, port=port, writer=writer, generators=generators, ready=True)


def cmd_apply(args, dry):
    rep = Report(dry)
    cfgs = load_agents()
    project, note = find_project(Path(args.project or os.getcwd()))
    if note:
        rep.warn(note)
    rep.info(f"项目目录：{project}")
    invoked = resolve_agents(args.agent, cfgs, rep)
    p4 = p4_probe(project)
    multi = args.all or bool(args.workspace)
    if args.all and not p4:
        sys.exit("--all 要按 P4 server 找本机的其他工作区，但当前项目不是 P4 工作区；用 --workspace <项目目录> 逐个指定")
    if multi and args.no_p4:
        sys.exit("--all / --workspace 不能与 --no-p4 同用：别的工作区的受控文件不能绕过 P4 直接写")
    if p4:
        rep.info(f"P4：client {p4['client']}，root {p4['root']}" + ("；--no-p4，项目文件直接写、不 checkout" if args.no_p4 else ""))
    else:
        rep.info("P4：不是 P4 工作区，项目文件直接写")
    registry = load_registry()
    main_ws = {"project": project, "client": None, "p4": p4, "rep": rep}
    workspace_assets(args, dry, cfgs, invoked, registry, main_ws, True)
    key, port = main_ws["key"], main_ws["port"]

    others = []
    if multi:
        if port:
            registry["ports"][port] = key  # 让后面的工作区按同一个 server 查到同一个库
        others = other_workspaces(args, project, p4, registry, key, rep)
        for i, ws in enumerate(others, 2):
            print(f"[{i}/{len(others) + 1}] {posix(ws['project'])}", file=sys.stderr, flush=True)
            ws.update(rep=Report(dry), expect=key, p4=None)
            with p4_client_env(ws["client"]):
                ws["p4"] = p4_probe(ws["project"])
                if p4 and ws["p4"] and ws["p4"]["stream"] != p4["stream"]:
                    ws["foreign"] = ws["p4"]["stream"] or "非 stream client"
                if not ws["p4"] and (p4 or ws["client"]):
                    ws["rep"].warn(f"认不出这个目录的 P4 client（期望 {ws['client'] or '未知'}）：可能没登录，或它不在 client 根目录下。"
                                   f"为免绕过 P4 直接写文件，跳过")
                    continue
                try:
                    workspace_assets(args, dry, cfgs, invoked, registry, ws, False)
                except RuntimeError as exc:
                    ws["rep"].warn(f"中途失败，这个工作区后面的步骤没做：{exc}")
    done = [ws for ws in [main_ws, *others] if ws.get("ready")]

    tail = Report(dry) if multi else rep  # 记忆库级 / 用户级的步骤只做一次；单工作区时并在同一份报告里
    lib = SHARED_ROOT / key
    register(registry, key, port, [ws["project"] for ws in done], tail)
    if not dry:
        save_registry(registry)
    for name in dict.fromkeys(["codex", *invoked]):
        if name != "claude":
            connect_agent_memory(cfgs[name], key, registry, tail, dry)

    for ws in done:
        with p4_client_env(ws["client"]):
            for name in ws["generators"]:
                run_generator(ws["project"], cfgs[name], ws["writer"], ws["rep"], args.regen, dry)
    rebuild_library(lib, key, port, tail, dry)
    library_health(lib, key, registry["libraries"][key]["workspaces"], tail)
    reports = [ws["rep"] for ws in [main_ws, *others]] + ([tail] if multi else [])
    for name in invoked:
        if cfgs[name].get("after") and any(r.acted for r in reports) and not dry:
            tail.todo(f"{cfgs[name]['label']}：{cfgs[name]['after']}")
    main_ws["writer"].finish()
    if multi:
        sections = [(f"当前工作区 {posix(project)}", ws_tag(project), rep, False)]
        for ws in others:
            client = ws["client"] or (ws["p4"] or {}).get("client")
            sections.append((posix(ws["project"]) + (f"（client {client}）" if client else ""), ws_tag(ws["project"]), ws["rep"], True))
        sections.append(("记忆库与用户级配置（各工作区共用，只做一次）", "", tail, False))
        pending = emit_all(sections, dry) or any(r.acted or r.problems for r in reports)
    else:
        rep.emit()
        pending = rep.acted or rep.problems or rep.todos
    return 1 if args.command == "check" and pending else 0


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="以 .claude/ 为源接入各 AI 工具，并按 P4 server 共享项目记忆")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "apply", "check"):
        p = sub.add_parser(name)
        p.add_argument("--agent", default="auto", help="发起工具，逗号分隔，取 agents.json 里登记的名字（claude,codex,antigravity,…）；默认按环境变量识别")
        p.add_argument("--project", help="项目目录（含 .claude/），默认从当前目录往上找")
        p.add_argument("--all", action="store_true",
                       help="连本机同一 P4 server 的其他工作区一起做（先用 workspaces 子命令看清单）；"
                            "别的工作区只建本机的链接、接入记忆和登记，P4 受控文件不在那边改")
        p.add_argument("--workspace", action="append", help="只带上指定的其他工作区（项目目录），可多次；不与 --all 同用时范围是 当前 + 这些")
        p.add_argument("--key", help="记忆库名，默认按 P4PORT 查登记表或推导")
        p.add_argument("--claude-memory-dir", help="Claude Code 的项目 memory 目录（系统提示里给出的路径），不传则按项目路径推导")
        p.add_argument("--cl", help="改动放进已有的 pending CL；默认按需新建")
        p.add_argument("--no-p4", action="store_true", help="不做 P4 checkout（非 P4 项目或只想看效果时用）")
        p.add_argument("--regen", action="store_true", help="生成物（如 .codex/setup.py 的产物）过期时 checkout 并重新生成")
    p = sub.add_parser("workspaces", help="当前项目是不是 P4 工作区；列出本机同一 P4 server 的全部工作区（只读）")
    p.add_argument("--project", help="项目目录（含 .claude/），默认从当前目录往上找")
    p.add_argument("--key", help="记忆库名，默认按 P4PORT 查登记表或推导")
    p = sub.add_parser("import-candidates")
    p.add_argument("--key", required=True)
    p.add_argument("--show", help="打印某一段的全文")
    p.add_argument("--all", action="store_true", help="连工作区明显不属于本库的也列出")
    p = sub.add_parser("mark-imported")
    p.add_argument("--key", required=True)
    p.add_argument("ids", nargs="+")
    p.add_argument("--decision", choices=["imported", "skipped"], default="imported")
    p.add_argument("--note")
    p = sub.add_parser("memory-index", help="记忆库两级索引：重建，或把扁平索引迁移成两级")
    p.add_argument("--key", required=True)
    p.add_argument("--migrate", action="store_true", help="扁平 MEMORY.md 按「## 分组」迁移成主题目录（迁移前整库备份）")
    p.add_argument("--map", help="分组→主题映射 JSON：{\"分组标题\": {\"dir\": \"英文目录名\", \"title\": ..., \"when\": ..., \"pinned\": true}}")
    p.add_argument("--plan", action="store_true", help="只预演")
    p = sub.add_parser("register-agent", help="把清单里没有的工具登记进 agents.json")
    p.add_argument("name", help="工具名，小写，如 zcode")
    p.add_argument("--label", help="显示名，如 ZCode")
    p.add_argument("--home", help="工具的用户级目录，~/ 开头，如 ~/.zcode；用来判断本机装没装")
    p.add_argument("--asset", action="append",
                   help="资产复用方式 <资产>=<方式>[:<值>]，可多次。资产：skills rules agents commands workflows hooks mcp；"
                        "方式：link:<项目内目录>（junction，depot 里不能有文件）、native（工具直接读 .claude）、"
                        "generator[:<脚本>]、claude-hooks:<工具设置文件>（hook 协议与 Claude Code 相同时生成 hook 桥）、"
                        "json-key:<文件>#<键>（MCP 同步）、toml-check:<文件>、route（默认，按 AGENTS.md 清单自读）")
    p.add_argument("--skill-link", action="append", help="等同 --asset skills=link:<目录>")
    p.add_argument("--native-claude-skills", action="store_true", help="等同 --asset skills=native")
    p.add_argument("--tool-map", action="append", help="hook 桥里 Claude 工具名到该工具工具名的映射，如 Edit=edit_file，可多次")
    p.add_argument("--event-map", action="append", help="hook 事件名映射，如 Stop=AfterAgent；值留空表示该工具没有这个事件")
    p.add_argument("--entry-file", help="项目级入口文件名，默认 AGENTS.md")
    p.add_argument("--user-skill-link", help="用户级 skill 目录，~/ 开头")
    p.add_argument("--user-entry", help="用户级全局指令文件，~/ 开头；共享记忆的说明写在这里")
    p.add_argument("--native-memory", help="工具自带记忆的位置描述")
    p.add_argument("--env", action="append", help="本工具注入子进程的环境变量名，可多次；用于自动识别")
    p.add_argument("--conflict-dir", action="append", help="不允许整个链接到 .claude 的项目内目录（如 .zcode），可多次")
    p.add_argument("--after", help="接入后要提醒用户做的事（如重开会话、审核 hooks）")
    p.add_argument("--force", action="store_true", help="允许改已实测的条目")
    args = parser.parse_args()
    if args.command == "register-agent":
        return cmd_register_agent(args)
    if args.command == "memory-index":
        return cmd_memory_index(args)
    if args.command == "import-candidates":
        return cmd_import_candidates(args)
    if args.command == "mark-imported":
        return cmd_mark_imported(args)
    if args.command == "workspaces":
        return cmd_workspaces(args)
    try:
        return cmd_apply(args, dry=args.command != "apply")
    except RuntimeError as exc:
        print("[FAIL] " + str(exc))
        return 2


if __name__ == "__main__":
    sys.exit(main())
