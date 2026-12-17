#!/usr/bin/env python3
"""tf.py inbox 的对答案测试：读 testdata/taskboards/ 这组样例任务板，结果要和 expected.json 一致。

用法:
  python test_tf_inbox.py            对答案，不一致时退出码 1 并打印第一处差异
  python test_tf_inbox.py --update   用当前解析结果重写 expected.json（改了模板或解析规则之后；改完同步到总台插件）

工作区池工具的「AI 工作总台」插件自己解析任务板，它的测试用的是同一组样例和同一份 expected.json。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tf  # noqa: E402

ROOT = os.path.join(HERE, 'testdata', 'taskboards')
EXPECTED = os.path.join(ROOT, 'expected.json')


def current():
    boards = tf.read_task_root(ROOT)
    return {'schema': tf.INBOX_SCHEMA, 'tasks': [dict(slug=slug, **b) for slug, b in boards.items()]}


def first_diff(a, b, path='$'):
    if type(a) is not type(b):
        return '%s: 类型不同 %r / %r' % (path, a, b)
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return '%s.%s: 只有一边有' % (path, k)
            d = first_diff(a[k], b[k], '%s.%s' % (path, k))
            if d:
                return d
        return ''
    if isinstance(a, list):
        if len(a) != len(b):
            return '%s: 长度 %d / %d' % (path, len(a), len(b))
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_diff(x, y, '%s[%d]' % (path, i))
            if d:
                return d
        return ''
    return '' if a == b else '%s: %r / %r' % (path, a, b)


def main(argv):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    got = current()
    if '--update' in argv:
        with open(EXPECTED, 'w', encoding='utf-8', newline='\r\n') as f:
            f.write(json.dumps(got, ensure_ascii=False, indent=2) + '\n')
        print('UPDATED %s' % EXPECTED)
        return 0
    with open(EXPECTED, encoding='utf-8') as f:
        want = json.load(f)
    diff = first_diff(want, got)
    if diff:
        print('FAIL 与 expected.json 不一致（期望 / 实际）：%s' % diff)
        return 1
    tasks = got['tasks']
    print('OK %d 张任务板，%d 件拍板项，%d 个工作包' % (
        len(tasks), sum(len(t['decisions']) for t in tasks), sum(len(t['packages']) for t in tasks)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
