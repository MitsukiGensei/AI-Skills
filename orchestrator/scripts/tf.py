#!/usr/bin/env python3
"""orchestrator 运行时辅助工具：跨宿主 PM 单例锁 + 运行度量（Claude / Antigravity / Codex）+ 跨任务待裁决清单。

用法:
  python tf.py lock acquire <task-dir> [--host auto|claude|codex|agy] [--root <workdir>]
  python tf.py lock check   <task-dir> [--host auto|claude|codex|agy]
  python tf.py lock release <task-dir>
  python tf.py metrics <会话 id 前缀 | transcript .jsonl 路径> [--since <ISO 时间>]
  python tf.py inbox <任务根> [--all] [--json]
"""
import argparse
import ctypes
from ctypes import wintypes
import datetime as dt
import glob
import json
import os
import re
import subprocess
import sys
from collections import Counter

HOME = os.path.expanduser('~')
SKILL_MARK = re.compile(r'^Base directory for this skill: .*skills[\\/]+(?:orchestrator|taskforce)\s*$', re.M)
AGY_SKILL_MARK = re.compile(r'skills[\\/]+(?:orchestrator|taskforce)[\\/]+SKILL\.md', re.I)
BOARD_WRITE = re.compile(
    r'(re\.sub|\.replace\(|sed\s+-i|Set-Content|Out-File|Add-Content|write_text|\.write\(|>\s*\S*taskboard)')
SIGNALS = ('R1-SKIPPED', 'XREVIEW-DEGRADED', 'CAPPED', 'STUCK', 'HALT', 'UNVERIFIED-EDITOR')

HOST_EXES = {
    'claude.exe': 'claude',
    'agy.exe': 'agy',
    'codex.exe': 'codex',
}


def _win_process_table():
    """Return {pid: (ppid, exe_name_lower)} using CreateToolhelp32Snapshot."""
    if sys.platform != 'win32':
        return {}
    TH32CS_SNAPPROCESS = 0x00000002

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ('dwSize', wintypes.DWORD),
            ('cntUsage', wintypes.DWORD),
            ('th32ProcessID', wintypes.DWORD),
            ('th32DefaultHeapID', ctypes.POINTER(ctypes.c_ulong)),
            ('th32ModuleID', wintypes.DWORD),
            ('cntThreads', wintypes.DWORD),
            ('th32ParentProcessID', wintypes.DWORD),
            ('pcPriClassBase', ctypes.c_long),
            ('dwFlags', wintypes.DWORD),
            ('szExeFile', wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.windll.kernel32
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == wintypes.HANDLE(-1).value:
        return {}
    table = {}
    try:
        pe = PROCESSENTRY32W()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        if kernel32.Process32FirstW(snap, ctypes.byref(pe)):
            while True:
                table[int(pe.th32ProcessID)] = (int(pe.th32ParentProcessID), str(pe.szExeFile).lower())
                if not kernel32.Process32NextW(snap, ctypes.byref(pe)):
                    break
    finally:
        kernel32.CloseHandle(snap)
    return table


def is_pid_alive(pid):
    if not pid or int(pid) <= 0:
        return False
    pid = int(pid)
    if sys.platform == 'win32':
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if h:
            try:
                code = wintypes.DWORD()
                if kernel32.GetExitCodeProcess(h, ctypes.byref(code)):
                    return int(code.value) == STILL_ACTIVE
            finally:
                kernel32.CloseHandle(h)
        # Fallback to snapshot if OpenProcess denied
        table = _win_process_table()
        if table:
            return pid in table
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


_TRANSIENT_EXES = {'python.exe', 'python3.exe', 'py.exe', 'bash.exe', 'sh.exe', 'powershell.exe', 'pwsh.exe',
                   'cmd.exe', 'conhost.exe', 'env.exe', 'winpty.exe', 'winpty-agent.exe'}


def resolve_host_and_pid(requested_host='auto'):
    claude_pid_env = os.environ.get('CLAUDE_PID', '').strip()
    if requested_host in ('auto', 'claude') and claude_pid_env.isdigit():
        return 'claude', int(claude_pid_env)

    table = _win_process_table()
    cur = os.getpid()
    seen = set()
    while cur and cur not in seen and cur in table:
        seen.add(cur)
        ppid, exe = table[cur]
        if exe in HOST_EXES:
            detected = HOST_EXES[exe]
            if requested_host == 'auto' or requested_host == detected:
                return detected, cur
        cur = ppid

    host = requested_host if requested_host != 'auto' else (
        'claude' if claude_pid_env.isdigit() else ('agy' if os.environ.get('ANTIGRAVITY_CLI') else 'unknown')
    )
    # No known host exe in the ancestry (ACP / proxy / wrapped launch): the direct parent is a
    # short-lived shell, so lock on the nearest ancestor that is not a shell or interpreter.
    cur = os.getppid()
    seen = set()
    while cur and cur not in seen and cur in table:
        seen.add(cur)
        ppid, exe = table[cur]
        if exe not in _TRANSIENT_EXES:
            return host, cur
        cur = ppid
    return host, os.getppid()


def cmd_lock(args):
    lock_path = os.path.join(args.task_dir, 'pm-lock.json')
    if args.action == 'release':
        if os.path.isfile(lock_path):
            os.remove(lock_path)
        print('RELEASED')
        return 0

    host, pid = resolve_host_and_pid(args.host)
    existing = None
    if os.path.isfile(lock_path):
        try:
            with open(lock_path, encoding='utf-8') as f:
                existing = json.load(f)
        except Exception:
            existing = None

    if existing:
        old_pid = existing.get('pid') or existing.get('claudePid')
        old_host = existing.get('host') or ('claude' if existing.get('claudePid') else 'unknown')
        if old_pid and int(old_pid) != int(pid) and is_pid_alive(old_pid):
            print('DUPLICATE host=%s pid=%s alive' % (old_host, old_pid))
            return 3
        if args.action == 'check':
            print('OWNER' if (old_pid and int(old_pid) == int(pid)) else 'TAKEOVER')
            return 0
    elif args.action == 'check':
        print('UNLOCKED')
        return 0

    os.makedirs(args.task_dir, exist_ok=True)
    payload = {
        'host': host,
        'pid': int(pid),
        'claudePid': int(pid) if host == 'claude' else None,
        'sessionId': (os.environ.get('CLAUDE_CODE_SESSION_ID') or os.environ.get('CODEX_THREAD_ID')
                      or os.environ.get('ANTIGRAVITY_CONVERSATION_ID') or ''),
        'terminal': os.environ.get('ORCA_TERMINAL_HANDLE') or '',
        'root': os.path.abspath(args.root or os.getcwd()),
        'at': dt.datetime.now().astimezone().isoformat(timespec='seconds'),
    }
    tmp = lock_path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\r\n') as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write('\n')
    os.replace(tmp, lock_path)
    print('LOCKED host=%s pid=%s' % (host, pid))
    return 0


def parse_ts(s):
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(s.strip().replace('Z', '+00:00'))
    except ValueError:
        return None
    return d.astimezone(dt.timezone.utc)


def before(ts, start):
    d = parse_ts(ts)
    return bool(start and d and d < start)


def find_transcript(arg):
    if arg.endswith('.jsonl') and os.path.isfile(arg):
        return arg
    pats = [
        os.path.join(HOME, '.claude', 'projects', '*', arg + '*.jsonl'),
        os.path.join(HOME, '.claude', 'orchestrator', '*', '*', '_baseline', arg + '*.jsonl'),
        os.path.join(HOME, '.gemini', 'antigravity-cli', 'brain', arg + '*', '.system_generated', 'logs', 'transcript.jsonl'),
        os.path.join(HOME, '.codex', 'sessions', '*', '*', '*', '*' + arg + '*.jsonl'),
    ]
    for pat in pats:
        hits = sorted(glob.glob(pat))
        if hits:
            return hits[0]
    return None


def records(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            try:
                yield json.loads(line)
            except ValueError:
                continue


def user_texts(o):
    c = (o.get('message') or {}).get('content')
    if isinstance(c, str):
        return [c]
    if isinstance(c, list):
        return [b.get('text', '') for b in c if isinstance(b, dict) and b.get('type') == 'text']
    return []


def detect_transcript_kind(path):
    norm = path.replace('\\', '/').lower()
    if '/antigravity-cli/brain/' in norm or norm.endswith('/transcript.jsonl'):
        for o in records(path):
            if 'step_index' in o and 'type' in o:
                return 'agy'
            break
    if '/.codex/sessions/' in norm or os.path.basename(norm).startswith('rollout-'):
        for o in records(path):
            if o.get('type') in ('session_meta', 'event_msg', 'response_item'):
                return 'codex'
            break
    return 'claude'


def fmt_m(n):
    return '%.1fM' % (n / 1e6)


def fmt_k(n):
    return '%dK' % round(n / 1e3)


def usage_stats_claude(path, since=None):
    seen = {}
    for n, o in enumerate(records(path)):
        m = o.get('message') or {}
        if o.get('type') != 'assistant' or not m.get('usage'):
            continue
        ts = o.get('timestamp') or ''
        if before(ts, since):
            continue
        mid = m.get('id') or ('line', n)
        if mid not in seen:
            seen[mid] = (ts, m['usage'])
    rows = sorted(seen.values(), key=lambda r: r[0])
    ctx = [u.get('input_tokens', 0) + u.get('cache_read_input_tokens', 0) + u.get('cache_creation_input_tokens', 0)
           for _, u in rows]
    return {
        'calls': len(rows),
        'cache_read': sum(u.get('cache_read_input_tokens', 0) for _, u in rows),
        'cache_write': sum(u.get('cache_creation_input_tokens', 0) for _, u in rows),
        'output': sum(u.get('output_tokens', 0) for _, u in rows),
        'start_ctx': ctx[0] if ctx else 0,
        'peak_ctx': max(ctx) if ctx else 0,
        'first_ts': rows[0][0] if rows else '',
        'last_ts': rows[-1][0] if rows else '',
    }


def metrics_agy(path, since=None):
    seg_start = since
    if not seg_start:
        for o in records(path):
            if o.get('type') == 'USER_INPUT' and re.search(r'orchestrator|taskforce', (o.get('content') or ''), re.I):
                seg_start = o.get('created_at')
                break
            if o.get('type') == 'PLANNER_RESPONSE':
                for tc in o.get('tool_calls') or []:
                    if AGY_SKILL_MARK.search(str((tc.get('args') or {}).get('Path') or '')):
                        seg_start = o.get('created_at')
                        break
                if seg_start:
                    break
    start_dt = parse_ts(seg_start)
    if since and not start_dt:
        print('ERROR: --since 解析不了：%s' % since)
        return 2

    calls = input_tot = cache_read = output_tot = 0
    ctx = []
    agents = sendmsg = fleet_launch = 0
    by_type, by_model = Counter(), Counter()
    signals = Counter()
    board_writes = standalone = 0
    for o in records(path):
        ts = o.get('created_at') or ''
        if before(ts, start_dt):
            continue
        if o.get('type') != 'PLANNER_RESPONSE':
            continue
        calls += 1
        inp_t = int(o.get('input_tokens') or 0)
        cr_t = int(o.get('cache_read_tokens') or 0)
        out_t = int(o.get('output_tokens') or 0)
        input_tot += inp_t
        cache_read += cr_t
        output_tot += out_t
        if inp_t or cr_t:
            ctx.append(inp_t + cr_t)
        txt = o.get('thinking') or ''
        for s in SIGNALS:
            signals[s] += txt.count(s)
        has_dispatch = False
        has_board = False
        for tc in o.get('tool_calls') or []:
            name = tc.get('name') or ''
            args = tc.get('args') or {}
            blob = json.dumps(args, ensure_ascii=False)
            for s in SIGNALS:
                signals[s] += blob.count(s)
            if name == 'invoke_subagent':
                agents += 1
                has_dispatch = True
                by_type[args.get('TypeName') or 'self'] += 1
                by_model[args.get('Model') or 'inherit'] += 1
            elif name == 'send_message':
                sendmsg += 1
                has_dispatch = True
            elif name == 'run_command':
                cmd = str(args.get('CommandLine') or '')
                if ('agent-fleet' in cmd or 'codex-fleet' in cmd) and '-Manifest' in cmd:
                    fleet_launch += 1
                    has_dispatch = True
                if 'taskboard' in cmd and BOARD_WRITE.search(cmd):
                    has_board = True
            elif name in ('write_file', 'edit_file'):
                if 'taskboard' in str(args.get('Path') or ''):
                    has_board = True
        if has_board:
            board_writes += 1
            if not has_dispatch:
                standalone += 1

    seg_note = '--since' if since else ('orchestrator 注入' if seg_start else '未找到注入记录，统计整段会话')
    print('host=agy session=%s segment_start=%s (%s)' % (os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(path))))[:8], seg_start or '-', seg_note))
    print('pm: calls=%d input=%s cache_read=%s output=%s start_ctx=%s peak_ctx=%s' % (
        calls, fmt_m(input_tot), fmt_m(cache_read), fmt_m(output_tot),
        fmt_k(ctx[0] if ctx else 0), fmt_k(max(ctx) if ctx else 0)))
    print('dispatch: invoke_subagent=%d [%s] model[%s] send_message=%d fleet_launch=%d' % (
        agents, ', '.join('%s %d' % kv for kv in by_type.most_common()),
        ', '.join('%s %d' % kv for kv in by_model.most_common()), sendmsg, fleet_launch))
    print('board: writes=%d standalone=%d' % (board_writes, standalone))
    print('signals: ' + ' '.join('%s=%d' % (s, signals[s]) for s in SIGNALS))
    print('source=%s' % path)
    return 0


def metrics_codex(path, since=None):
    start_dt = parse_ts(since) if since else None
    if since and not start_dt:
        print('ERROR: --since 解析不了：%s' % since)
        return 2
    calls = inp_tot = cr_tot = out_tot = 0
    ctx = []
    tools = Counter()
    fleet_launch = 0
    for o in records(path):
        ts = o.get('timestamp') or ''
        if before(ts, start_dt):
            continue
        tp = o.get('type')
        pl = o.get('payload') or {}
        if tp == 'event_msg' and pl.get('type') == 'token_count':
            last = ((pl.get('info') or {}).get('last_token_usage') or {})
            if last:
                calls += 1
                it = int(last.get('input_tokens') or 0)
                ct = int(last.get('cached_input_tokens') or 0)
                ot = int(last.get('output_tokens') or 0)
                inp_tot += it
                cr_tot += ct
                out_tot += ot
                if it or ct:
                    ctx.append(it + ct)
        elif tp == 'response_item' and pl.get('type') in ('function_call', 'custom_tool_call'):
            nm = pl.get('name') or 'tool'
            tools[nm] += 1
            if ('agent-fleet' in str(pl.get('arguments') or '') or 'codex-fleet' in str(pl.get('arguments') or '')) and '-Manifest' in str(pl.get('arguments') or ''):
                fleet_launch += 1

    print('host=codex session=%s' % os.path.basename(path)[:16])
    print('pm: token_events=%d input=%s cached=%s output=%s start_ctx=%s peak_ctx=%s' % (
        calls, fmt_m(inp_tot), fmt_m(cr_tot), fmt_m(out_tot),
        fmt_k(ctx[0] if ctx else 0), fmt_k(max(ctx) if ctx else 0)))
    print('tools: %s fleet_launch=%d' % (', '.join('%s %d' % kv for kv in tools.most_common(6)), fleet_launch))
    print('source=%s' % path)
    return 0


def metrics(arg, since=None):
    path = find_transcript(arg)
    if not path:
        print('ERROR: 找不到会话 transcript：%s（已查 ~/.claude/projects、~/.gemini/antigravity-cli/brain、~/.codex/sessions 与 _baseline/）' % arg)
        return 2

    kind = detect_transcript_kind(path)
    if kind == 'agy':
        return metrics_agy(path, since)
    if kind == 'codex':
        return metrics_codex(path, since)

    seg_start = since
    if not seg_start:
        for o in records(path):
            if o.get('type') == 'user' and any(SKILL_MARK.search(t) for t in user_texts(o)):
                seg_start = o.get('timestamp')
                break
    seg_note = '--since' if since else ('orchestrator 注入' if seg_start else '未找到注入记录，统计整段会话')

    start_dt = parse_ts(seg_start)
    if since and not start_dt:
        print('ERROR: --since 解析不了：%s' % since)
        return 2
    pm = usage_stats_claude(path, start_dt)

    compact = 0
    agents = 0
    by_type, by_model = Counter(), Counter()
    sendmsg = codex_launch = receipt_review = 0
    signals = Counter()
    msg_tools = {}
    notify_n = notify_chars = 0
    for n, o in enumerate(records(path)):
        ts = o.get('timestamp') or ''
        if before(ts, start_dt):
            continue
        if o.get('type') == 'system' and o.get('subtype') == 'compact_boundary':
            compact += 1
        if o.get('type') == 'user':
            for t in user_texts(o):
                if '<task-notification>' in t:
                    notify_n += 1
                    notify_chars += len(t)
        if o.get('type') != 'assistant':
            continue
        m = o.get('message') or {}
        mid = m.get('id') or ('line', n)
        for b in m.get('content') or []:
            if not isinstance(b, dict):
                continue
            if b.get('type') == 'text':
                for s in SIGNALS:
                    signals[s] += b.get('text', '').count(s)
                continue
            if b.get('type') != 'tool_use':
                continue
            name, inp = b.get('name'), b.get('input') or {}
            blob = ' '.join(str(inp.get(k) or '') for k in ('command', 'new_string', 'content', 'prompt', 'message'))
            for s in SIGNALS:
                signals[s] += blob.count(s)
            board = False
            if name in ('Agent', 'Task'):
                agents += 1
                by_type[inp.get('subagent_type') or 'general-purpose'] += 1
                by_model[inp.get('model') or 'inherit'] += 1
                if inp.get('subagent_type') == 'code-reviewer' and 'receipt' in (inp.get('description') or '').lower():
                    receipt_review += 1
            elif name == 'SendMessage':
                sendmsg += 1
            elif name in ('Bash', 'PowerShell'):
                cmd = inp.get('command') or ''
                if ('codex-fleet' in cmd or 'agent-fleet' in cmd) and '-Manifest' in cmd:
                    codex_launch += 1
                    name = 'fleet-launch'
                board = 'taskboard' in cmd and bool(BOARD_WRITE.search(cmd))
            elif name in ('Edit', 'Write'):
                board = 'taskboard' in (inp.get('file_path') or '')
            msg_tools.setdefault(mid, []).append((name, board))

    board_writes = sum(1 for tools in msg_tools.values() for _, bw in tools if bw)
    standalone = sum(1 for tools in msg_tools.values() for _, bw in tools
                     if bw and not any(n in ('Agent', 'Task', 'SendMessage', 'fleet-launch') for n, _ in tools))

    sub_dir = path[:-len('.jsonl')] + os.sep + 'subagents'
    sub_files, sub_calls, sub_cr = 0, 0, 0
    spans = []
    for f in sorted(glob.glob(os.path.join(sub_dir, 'agent-*.jsonl'))):
        st = usage_stats_claude(f)
        if before(st['first_ts'], start_dt):
            continue
        sub_files += 1
        sub_calls += st['calls']
        sub_cr += st['cache_read']
        a, b = parse_ts(st['first_ts']), parse_ts(st['last_ts'])
        if a and b:
            spans.append((a, b))
    share = pm['cache_read'] / (pm['cache_read'] + sub_cr) * 100 if (pm['cache_read'] + sub_cr) else 0

    print('host=claude session=%s segment_start=%s (%s)' % (os.path.basename(path)[:8], seg_start or '-', seg_note))
    print('pm: calls=%d cache_read=%s cache_write=%s output=%s start_ctx=%s peak_ctx=%s compact=%d' % (
        pm['calls'], fmt_m(pm['cache_read']), fmt_m(pm['cache_write']), fmt_m(pm['output']),
        fmt_k(pm['start_ctx']), fmt_k(pm['peak_ctx']), compact))
    print('sub: agents=%d calls=%d cache_read=%s pm_share=%.1f%%' % (sub_files, sub_calls, fmt_m(sub_cr), share))
    print('dispatch: Agent=%d [%s] model[%s] SendMessage=%d fleet_launch=%d' % (
        agents, ', '.join('%s %d' % kv for kv in by_type.most_common()),
        ', '.join('%s %d' % kv for kv in by_model.most_common()), sendmsg, codex_launch))
    # 并行度（v1.9.0）。退场条件：连续两个版本没人据此调 §2.4 车道上限就删掉这段。
    # 批大小 = 同一条消息里的派工数（Agent + SendMessage + 外援 launch）；并发 = subagent 首末记录区间的重叠数，
    # 含 agent 空等，偏高估。
    DISPATCH = ('Agent', 'Task', 'SendMessage', 'fleet-launch')
    batch = Counter(k for k in (sum(1 for nm, _ in tools if nm in DISPATCH) for tools in msg_tools.values()) if k)
    total_batches = sum(batch.values())
    single_pct = batch[1] * 100.0 / total_batches if total_batches else 0
    events = sorted([(a, 1) for a, _ in spans] + [(b, -1) for _, b in spans], key=lambda e: (e[0], e[1]))
    cur = peak = 0
    busy = weighted = 0.0
    last = None
    for t, d in events:
        if last is not None and cur > 0:
            dt = (t - last).total_seconds()
            busy += dt
            weighted += dt * cur
        cur += d
        peak = max(peak, cur)
        last = t
    print('parallel: batch[%s] single=%.0f%% avg_conc=%.2f peak_conc=%d busy=%.1fh notify=%d avg_notify_chars=%d' % (
        ', '.join('%d:%d' % kv for kv in sorted(batch.items())), single_pct,
        weighted / busy if busy else 0, peak, busy / 3600,
        notify_n, notify_chars // notify_n if notify_n else 0))
    print('board: writes=%d standalone=%d（standalone = 同一条消息里没有派工 / 派修 / 外援启动的写板，含回合末合法的单独落盘）' % (board_writes, standalone))
    print('review: receipt_rereview=%d R1-SKIPPED=%d' % (receipt_review, signals['R1-SKIPPED']))
    print('signals: ' + ' '.join('%s=%d' % (s, signals[s]) for s in SIGNALS if s != 'R1-SKIPPED'))
    print('source=%s' % path)
    return 0


# inbox 子命令：扫任务根下所有 taskboard.md，列出「待用户裁决」表里状态还是 open 的事，按「父任务」行缩进成树。只读。
#   触发：phase-setup.md「同期任务探测」每次开工跑一次；用户也可以手动跑。
#   消费：PM 的开工确认消息（「另有 N 件在等你」）和用户本人。
#   退场：任务根下带「## 待用户裁决」表的任务板满 10 张后，这些表的状态列大多没人维护（open 行与实际不符），
#         或连续两个月没有一次开工确认用到它的输出，就删除本子命令和 phase-setup.md 里调用它的那两行。
# 任务板的这几处写法同时被 工作区池工具的「AI 工作总台」插件读（它不运行本脚本，自己解析）：
#   头部的 任务档 / 目标 / 用户原话 / 父任务，「待用户裁决」表，「工作包」表，以及 pm-lock.json。
#   改这里的解析规则或 --json 的字段，要和插件一起改；两边用同一组样例任务板对答案（scripts/testdata/taskboards/）。
BOARD_NAME = 'taskboard.md'
INBOX_HEADING = '待用户裁决'
PACKAGES_HEADING = '工作包'
INBOX_SCHEMA = 1
PIPE_MARK = '\x00'
DECISION_STATUS = {'open': 'open', '已答': 'answered', '撤回': 'withdrawn'}
EXT_PREFIX = re.compile(r'^\s*[「【\[]?\s*扩展项\s*[」】\]]?\s*[:：·\-—]*\s*')


def _table_cells(line):
    cells = line.strip().replace('\\|', PIPE_MARK).split('|')
    if cells and not cells[0].strip():
        cells = cells[1:]
    if cells and not cells[-1].strip():
        cells = cells[:-1]
    return [c.strip().replace(PIPE_MARK, '|') for c in cells]


def _section_table(lines, heading):
    """取「## <heading>」这一节里的表：返回 (表头, [行])；没有这一节返回 None，有节没表返回 ([], [])。"""
    start = next((i for i, l in enumerate(lines) if l.startswith('## ') and l[3:].strip() == heading), None)
    if start is None:
        return None
    header, rows = None, []
    for l in lines[start + 1:]:
        if l.startswith('## '):
            break
        if not l.lstrip().startswith('|'):
            continue
        cells = _table_cells(l)
        if header is None:
            header = cells
        elif cells and all(re.fullmatch(r':?-+:?', c) for c in cells):
            continue
        else:
            rows.append(cells)
    return (header or [], rows)


def _column(header, name):
    return next((i for i, h in enumerate(header) if name in h), None)


def _cell(cells, index):
    return cells[index] if index is not None and index < len(cells) else ''


def _options(cell):
    """「A 标签：一句后果<br>B 标签：一句后果」→ [{key, label, cost}]。不是这个写法的片段不算选项。"""
    found = []
    for part in re.split(r'<br\s*/?>', cell, flags=re.I):
        m = re.match(r'([A-Z])[ \u3000]+(.+)$', part.strip())
        if not m:
            continue
        label, _, cost = re.split(r'([:：])', m.group(2), maxsplit=1) if re.search(r'[:：]', m.group(2)) else (m.group(2), '', '')
        found.append({'key': m.group(1), 'label': label.strip(), 'cost': cost.strip()})
    return found


def read_board(path):
    """读一张任务板。返回 dict：title / tier / goal / said / parent / decisions / packages / note（解析不了时的原因，否则为空）。"""
    with open(path, encoding='utf-8', errors='replace') as f:
        lines = f.read().replace('\r\n', '\n').split('\n')
    info = {'title': '', 'tier': '', 'goal': '', 'said': '', 'parent': None, 'decisions': [], 'packages': [], 'note': ''}
    first_section = next((i for i, l in enumerate(lines) if l.startswith('## ')), len(lines))
    for l in lines[:first_section]:
        if l.startswith('# ') and not info['title']:
            tier = re.search(r'任务档[:：]\s*([SML])', l)
            info['tier'] = tier.group(1) if tier else ''
            info['title'] = re.sub(r'\s+任务档[:：].*$', '', l[2:]).strip()
        for key, name in (('goal', '目标'), ('said', '用户原话')):
            m = re.match(name + r'[:：]\s*(.*)$', l)
            if m and not info[key] and not m.group(1).startswith('<'):
                info[key] = m.group(1).strip()
        m = re.match(r'父任务[:：]\s*(.*)$', l)
        if m:
            value = re.split(r'[\s（(]', m.group(1).strip().strip('`'), maxsplit=1)[0].strip('`')
            if value and value != '无' and not value.startswith('<'):
                info['parent'] = value

    packages = _section_table(lines, PACKAGES_HEADING)
    if packages and packages[0]:
        header, rows = packages
        col = {name: _column(header, name) for name in ('ID', '范围', '状态', '备注')}
        if col['ID'] is not None and col['状态'] is not None:
            for cells in rows:
                if _cell(cells, col['ID']):
                    info['packages'].append({'id': _cell(cells, col['ID']), 'scope': _cell(cells, col['范围']),
                                             'status': _cell(cells, col['状态']), 'note': _cell(cells, col['备注'])})

    table = _section_table(lines, INBOX_HEADING)
    if table is None:
        info['note'] = '旧格式（没有「## %s」表）' % INBOX_HEADING
        return info
    header, rows = table
    if not header:
        return info
    col = {name: _column(header, name) for name in ('#', '问题', '选项', '建议', '提出', '状态', '答复')}
    if col['状态'] is None or col['问题'] is None:
        info['note'] = '「%s」表头缺「问题」或「状态」列' % INBOX_HEADING
        return info
    for cells in rows:
        if len(cells) <= max(col['状态'], col['问题']) or not cells[col['问题']]:
            continue
        question = cells[col['问题']]
        ext = bool(re.match(r'\s*[「【\[]?\s*扩展项', question))
        raw = cells[col['状态']]
        recommend = re.match(r'[A-Z](?![A-Za-z])', _cell(cells, col['建议']))
        info['decisions'].append({
            'n': _cell(cells, col['#']), 'question': EXT_PREFIX.sub('', question) if ext else question, 'ext': ext,
            'options': _options(_cell(cells, col['选项'])), 'recommend': recommend.group(0) if recommend else '',
            'raised': _cell(cells, col['提出']),
            'status': 'open' if raw.lower().startswith('open') else DECISION_STATUS.get(raw, 'other'),
            'answer': _cell(cells, col['答复'])})
    return info


def read_lock(task_dir):
    """任务目录里的 PM 锁：没有或读不了返回 None。"""
    try:
        with open(os.path.join(task_dir, 'pm-lock.json'), encoding='utf-8') as f:
            lock = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(lock, dict):
        return None
    return {'host': lock.get('host') or '', 'sessionId': lock.get('sessionId') or '', 'root': lock.get('root') or '',
            'at': lock.get('at') or ''}


def read_task_root(root):
    """任务根下的全部任务，按 slug 排序：{slug: read_board 的结果 + lock}。下划线开头的目录不是任务。"""
    boards = {}
    for slug in sorted(os.listdir(root)):
        path = os.path.join(root, slug, BOARD_NAME)
        if not slug.startswith('_') and os.path.isfile(path):
            boards[slug] = read_board(path)
            boards[slug]['lock'] = read_lock(os.path.join(root, slug))
    return boards


def cmd_inbox(args):
    root = os.path.abspath(os.path.expanduser(args.task_root))
    if not os.path.isdir(root):
        print('ERROR: 任务根不存在：%s' % root)
        return 2
    boards = read_task_root(root)
    if args.json:
        tasks = [dict(slug=slug, **b) for slug, b in boards.items()]
        print(json.dumps({'schema': INBOX_SCHEMA, 'tasks': tasks}, ensure_ascii=False, indent=2))
        return 0
    opened = {slug: [d for d in b['decisions'] if d['status'] == 'open'] for slug, b in boards.items()}

    children = {}
    for slug, b in boards.items():
        if b['parent'] in boards and b['parent'] != slug:
            children.setdefault(b['parent'], []).append(slug)

    def subtree_open(slug, seen):
        if slug in seen:
            return 0
        seen.add(slug)
        return len(opened[slug]) + sum(subtree_open(c, seen) for c in children.get(slug, []))

    out = []
    printed = set()

    def emit(slug, depth, looped=False):
        if slug in printed:
            return
        printed.add(slug)
        b = boards[slug]
        shown = len(opened[slug]) if looped else subtree_open(slug, set())
        if not args.all and shown == 0:
            return
        pad = '  ' * depth
        tail = ''
        if looped:
            tail = '（父任务链成环：父任务写的是 %s）' % b['parent']
        elif b['parent'] and b['parent'] not in boards:
            tail = '（父任务 %s 不在任务根）' % b['parent']
        out.append('%s%s  [open %d]  %s%s' % (pad, slug, len(opened[slug]), b['title'], tail))
        for d in opened[slug]:
            out.append('%s  - %s%s' % (pad, d['question'], '（%s）' % d['raised'] if d['raised'] else ''))
        if not looped:
            for c in children.get(slug, []):
                emit(c, depth + 1)

    for slug, b in boards.items():
        if b['parent'] not in boards or b['parent'] == slug:
            emit(slug, 0)
    for slug in boards:  # 父任务互相指成环的，从根走不到：平铺列出并标明，不递归
        emit(slug, 0, looped=True)

    total = sum(len(v) for v in opened.values())
    waiting = sum(1 for v in opened.values() if v)
    if total:
        print('待用户裁决 %d 件，分布在 %d 个任务（任务根 %s，共 %d 张任务板）' % (total, waiting, root, len(boards)))
    else:
        print('没有 open 的待用户裁决项（任务根 %s，共 %d 张任务板）' % (root, len(boards)))
    for line in out:
        print(line)
    notes = Counter(b['note'] for b in boards.values() if b['note'])
    for note, n in sorted(notes.items()):
        print('未解析 %d 张：%s' % (n, note))
        if args.all:
            print('  ' + ' '.join(s for s, b in boards.items() if b['note'] == note))
    return 0


def main(argv):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    if not argv:
        print(__doc__.strip())
        return 2

    if argv[0] == 'lock':
        p = argparse.ArgumentParser(prog='tf.py lock')
        p.add_argument('action', choices=['acquire', 'check', 'release'])
        p.add_argument('task_dir')
        p.add_argument('--host', default='auto', choices=['auto', 'claude', 'codex', 'agy'])
        p.add_argument('--root', default='')
        return cmd_lock(p.parse_args(argv[1:]))

    if argv[0] == 'metrics':
        if len(argv) < 2:
            print(__doc__.strip())
            return 2
        since = None
        if '--since' in argv:
            i = argv.index('--since')
            if i + 1 >= len(argv):
                print('ERROR: --since 需要一个 ISO 时间')
                return 2
            since = argv[i + 1]
        return metrics(argv[1], since)

    if argv[0] == 'inbox':
        p = argparse.ArgumentParser(prog='tf.py inbox')
        p.add_argument('task_root')
        p.add_argument('--all', action='store_true', help='连没有 open 项的任务和未解析的任务板也列出')
        p.add_argument('--json', action='store_true', help='输出全部任务的结构化数据（总台插件对答案用）')
        return cmd_inbox(p.parse_args(argv[1:]))

    print(__doc__.strip())
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
