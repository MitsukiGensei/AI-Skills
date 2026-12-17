# 样例任务根（示例数据，全是编的）

`tf.py inbox --json` 和 工作区池工具的「AI 工作总台」插件各自解析任务板。
两边都拿这个目录当输入，输出要和 `expected.json` 一致（`python test_tf_inbox.py`；插件那边是 `test/tasks.test.mjs`，样例是从这里拷过去的）。
改了任务板模板或解析规则：先改这里的样例和 `expected.json`，再同步到插件。
