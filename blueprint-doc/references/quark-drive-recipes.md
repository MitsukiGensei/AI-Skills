# 夸克网盘存取与 HTML 文档配方

> 文档是 HTML 单文件，存放在用户的夸克网盘，底层是 quarkclouddrive 技能的命令行。本文件给出目录约定、HTML 写法、存取命令、画图规则和已知的坑。
> 命令行行为变了（报错码、字段名）时以实际返回为准，并更新本文件。

## 目录

0. 目录约定
1. 前置条件
2. HTML 写法
3. 列出与取回
4. 新建或替换上传
5. 画图
6. 自检脚本
7. 已知的坑

下文 `<skill>` 指本技能目录，`<quark>` 指 quarkclouddrive 技能目录（都在 `~/.claude/skills/` 下）。

## 0. 目录约定

```text
夸克网盘/
├── 个人杂项/            个人文件，本技能不碰
├── AI技术文档/          本技能的落点
│   ├── <文档标题>/       一份文档一个文件夹，文件夹名就是文档标题
│   │   ├── <文档标题>.html      单篇文档：文件与文件夹同名
│   │   ├── 01-<篇名>.html       多篇文档：按阅读顺序编号，一篇一个文件
│   │   └── 02-<篇名>.html
│   └── _历史版本/<时间戳>/<文档标题>/   被替换下来的旧版，整份保存
└── 代码仓库/            本技能不碰
```

- 文档标题即文件夹名，一个主题只有一个文件夹。
- 每一篇都是自包含的 HTML 单文件：样式、脚本、图（内联 SVG）全在文件里，不引用任何外部资源，离线用浏览器直接打开就能看。没有 `images/` 目录。
- 一份文档篇幅过大、需要拆分时，把单篇的 `<文档标题>.html` 改成 `01-…`、`02-…` 多篇，不要另建文件夹。
- `_历史版本/` 只由脚本写入，不手工放东西；需要清理时由用户在网盘 App 里删除。2026-10-15 之前的 Markdown 版旧文档在 `_历史版本/20261015-113638/` 里。

## 1. 前置条件

- quarkclouddrive 技能已安装并授权。没装或没授权时，告诉用户先装好并授权，文档在本地照常写完，并给出本地路径。授权恢复后再上传。
- 每轮用户输入后，第一次调用夸克网盘之前，按 quarkclouddrive 技能的要求做一次安装检查。
- 脚本输出里出现 `NOTICE:` 行时，按 quarkclouddrive 技能的规则，把行内文本原样展示给用户。
- 需要按 quarkclouddrive 技能的约定传会话参数时，在子命令前加 `--session-id <id> --session-input "<用户原话>"`。

## 2. HTML 写法

每一篇都从模板 `<skill>/assets/doc-template.html` 复制开始。模板里的 `<style>` 和 `<script>` 原样保留，只改三处：

| 占位 | 填什么 |
| --- | --- |
| `{{TITLE}}` | 单篇写文档标题；多篇写 `<篇名> · <文档标题>` |
| `{{PARTS_NAV}}` | 单篇删掉；多篇写各篇链接，当前篇带 `aria-current="page"`（见下） |
| `{{CONTENT}}` | 正文 |

模板已经提供：左侧自动目录（由 h2、h3 生成，窄屏折叠）、滚动时高亮当前节、C# / Lua / JSON 代码着色、深浅色主题（跟随系统，可手动切换）、打印样式。

正文元素一律用下面这几种，不要自造样式：

```html
<h1 id="标题">文档标题</h1>
<p class="byline"><time datetime="2026-10-15">2026-10-15</time> · 作者</p>
<p>导语：一两句话说清这套框架最核心的设计判断。</p>

<h2 id="1-设计总则">1. 设计总则</h2>
<h3 id="11-分层">1.1 分层</h3>
<p>段落。行内代码用 <code>PoseStore</code>。强调用 <strong>加粗</strong>。</p>
<ul><li><p>列表项</p></li></ul>
<ol><li><p>有先后的步骤</p></li></ol>

<div class="table-wrap"><table>
<thead><tr><th>参数</th><th>参考值</th><th>调大</th><th>调小</th></tr></thead>
<tbody><tr><td>每帧创建上限</td><td>8</td><td>…</td><td>…</td></tr></tbody>
</table></div>

<pre><code class="language-csharp">class PoseStore
{
    List&lt;Pose&gt; poses;   // 尖括号和 &amp; 必须转义
}
</code></pre>

<ul><li data-checked="false"><p><input type="checkbox" disabled> 复刻验收清单的一项</p></li></ul>

<figure class="diagram">
  <svg viewBox="0 0 760 440" role="img" aria-label="图的结论">…</svg>
  <figcaption>图的说明</figcaption>
</figure>
```

- **h2、h3 必须带 id**，并且全文唯一。id 用标题文字去掉标点后的写法，例如 `3.1 根管理器` 写成 `31-根管理器`。目录和跨篇链接都靠它。
- **伪代码里的 `<`、`>`、`&` 必须转义**成 `&lt;`、`&gt;`、`&amp;`，否则 `List<int>` 会被浏览器当成标签吞掉。代码块语言只用 `csharp`；示意性的纯文本用 `language-text`。
- 跨篇链接写相对文件名：`<a href="02-战斗框架.html#4-生命结算">生命结算</a>`。
- 多篇导航放在 `{{PARTS_NAV}}` 位置：

  ```html
  <nav class="parts"><a href="01-技术栈与架构.html" aria-current="page">01 技术栈与架构</a><a href="02-战斗框架.html">02 战斗框架</a></nav>
  ```
  每一篇都要放一份，只有 `aria-current` 的位置不同。新增一篇时，所有篇的导航一起改。
- 待写标记写成 HTML 注释：`<!-- 待写：本节要讲…… -->`，上传前必须清零。
- 文件编码 UTF-8。

## 3. 列出与取回

所有存取都走 `<skill>/scripts/quark_docs.py`，不要直接拼命令行。原因见第 7 节。

```bash
python <skill>/scripts/quark_docs.py ls "AI技术文档"                 # 有哪些文档
python <skill>/scripts/quark_docs.py ls "AI技术文档/<文档标题>"       # 一份文档里有哪些文件
python <skill>/scripts/quark_docs.py pull "AI技术文档/<文档标题>" <本地工作目录>/<文档标题>
```

- 网盘路径从根目录写起，用 `/` 分隔。
- `pull` 取回整个文件夹（跳过 `_历史版本/`），并逐个核对文件大小。
- 本地工作目录放在临时目录或 scratchpad，不要放进项目工程目录。
- 读一篇很长的 HTML 时，用搜索定位到要改的节再读那一段，不要整篇读进上下文。

## 4. 新建或替换上传

一份文档整份上传。本地文件夹名必须与网盘上的文档标题一致。

```bash
# 先预演：看会上传哪些文件、会不会替换旧版
python <skill>/scripts/quark_docs.py push <本地工作目录>/<文档标题> "AI技术文档" --dry-run

# 新建（网盘上还没有这份文档）
python <skill>/scripts/quark_docs.py push <本地工作目录>/<文档标题> "AI技术文档"

# 更新（网盘上已有）：旧版整个文件夹移进 AI技术文档/_历史版本/<时间戳>/，再上传新版
python <skill>/scripts/quark_docs.py push <本地工作目录>/<文档标题> "AI技术文档" --replace

# 一次更新多份：共用一个时间戳，旧版落在同一个历史目录
python <skill>/scripts/quark_docs.py push <文件夹A> <文件夹B> "AI技术文档" --replace

# 中途失败后续跑：沿用上一次输出里的时间戳
python <skill>/scripts/quark_docs.py push <文件夹...> "AI技术文档" --replace --stamp <时间戳>
```

- 网盘上已有同名文档、却没带 `--replace` 时，脚本会拒绝执行，网盘不会有任何改动。
- 上传前，本地文件夹必须是完整的一份文档：所有篇都在。更新时用 `pull` 取回的整份作为起点，只改需要改的文件。
- 一份文档只在全部自检通过后上传一次。中途反复上传，每次都会留下一份历史版本。
- 替换是"先移走旧版，再上传新版"两步。上传失败时，旧版已经在历史目录里，网盘上暂时没有这份文档：修好原因后用 `--stamp` 续跑即可，旧版不会丢。
- 上传后用 `ls` 核对文件数和大小。

## 5. 画图

图是写在正文里的内联 SVG，放在 `<figure class="diagram">` 里。

```html
<figure class="diagram">
<svg viewBox="0 0 760 300" role="img" aria-label="上层创建下层，下层不引用上层" font-size="13">
  <defs><marker id="arch-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0L10 5L0 10z" fill="var(--d-edge)"/></marker></defs>
  <text x="24" y="34" font-size="15" font-weight="600" fill="var(--d-ink)">上层创建下层，下层不引用上层</text>
  <g id="box-app">
    <rect x="24" y="56" width="340" height="56" rx="8" fill="none" stroke="var(--d-edge)" stroke-width="1.25"/>
    <text x="40" y="80" font-weight="600" fill="var(--d-ink)">应用级</text>
    <text x="40" y="98" font-size="11.5" fill="var(--d-quiet)">进程启动到退出</text>
  </g>
  <path d="M194 112V140" fill="none" stroke="var(--d-edge)" stroke-width="1.25" marker-end="url(#arch-arrow)"/>
</svg>
<figcaption>架构分层 · 3 层生命周期</figcaption>
</figure>
```

- 宽度固定 760，`viewBox` 写 `0 0 760 H`，H 按内容加约 24 的边距。不写 `width`、`height`，由模板样式自适应；窄屏下图保持最小 600 宽，可横向滑动。
- 颜色只用模板定义的变量，深浅色主题会自动切换：

| 变量 | 用途 |
| --- | --- |
| `var(--d-ink)` | 文字、方框标题 |
| `var(--d-quiet)` | 次要文字、连线旁的说明 |
| `var(--d-edge)` | 普通方框边框、连线、箭头 |
| `var(--d-rule)` | 泳道、分组框等弱边框 |
| `var(--d-tint)` | 分组底色、说明条底色 |
| `var(--d-accent)` | 强调方框（全图最多一个）的边框；底色用它加 `fill-opacity="0.12"` |

- 字体不用写，继承页面字体。
- **marker、渐变等的 id 全篇唯一**：一篇里有多张图时，给 id 加上图的前缀（`arch-arrow`、`combat-arrow`）。
- 每个方框连同它的文字包进一个带 `id` 的 `<g>`，`id` 用英文短名，便于以后定位修改。
- 连线走方框之间的空隙，起止点落在方框边上，不穿过方框和文字。
- 文字不会自动换行。中文字符按字号估宽：13 号字每个字约 13 个单位，11.5 号字约 11.5 个单位。宽 200 的方框，13 号粗体标题最多约 13 个字，11.5 号正文最多约 15 个字。写完逐行核对。
- 第一行文字是图的结论，而不是图的主题。全图最多强调一个方框，并在结论里解释它为什么特殊。
- 图下面写一句读图说明：从哪里看起，箭头表示什么。

## 6. 自检脚本

```bash
# 结构校验：标签闭合、伪代码里未转义的 <、id 重复、h2/h3 缺 id、外部资源、残留待写标记
python <skill>/scripts/check_html.py <本地工作目录>/<文档标题>

# 图的渲染检查：每张图出一张 PNG（默认写到系统临时目录），浅色、深色各看一遍
python <skill>/scripts/render_svg.py <某一篇.html>
python <skill>/scripts/render_svg.py <某一篇.html> --dark
```

渲染出的 PNG 用读图工具打开，检查三点：文字有没有溢出方框；连线有没有穿过文字；内容有没有被画布边缘截断。有问题就改 SVG 再渲染。

脱敏扫描照常对每一篇 HTML 跑（见 SKILL.md 第 4 步），它也会检查 `<code class="language-…">` 的语言。

## 7. 已知的坑

| 现象 | 原因 | 做法 |
| --- | --- | --- |
| 移动或下载报"文件不存在" | FID 是带时效的加密令牌，换一次查询就变 | 每次操作前现查，脚本已处理；自己写命令时也不要缓存 FID |
| 一次移动多个文件报"文件不存在" | 命令行一次传多个 FID 时失败，单个就成功 | 一次只移一个，脚本已处理 |
| 上传报"文件不存在"，路径指向临时目录 | 命令行在临时目录里运行，相对路径解析错了位置 | 脚本已改为先转绝对路径；旧版已被移走的，用 `--stamp` 续跑 |
| 网盘上出现"xxx(1).html" | 没有覆盖上传，同名文件会被自动改名 | 更新一律走 `push --replace`，不要直接上传到已有文档的文件夹 |
| 想删旧文件却没有命令 | 命令行没有删除功能 | 旧版进 `_历史版本/`，需要清理时请用户在 App 里删 |
| 项目目录里多出 `browse/` 文件夹 | 浏览命令把清单写进当前目录 | 脚本固定在系统临时目录里运行命令行 |
| `create-folder` 不带父目录时建到了别处 | 不传父目录时，建在服务端的默认目录，不是根目录 | 脚本一律从根目录按路径建；同名目录已存在时会直接返回它，不会重复建 |
| 伪代码在浏览器里少了一截 | `List<int>` 这类尖括号没转义，被当成标签 | 写时转义；`check_html.py` 会报出来 |
| 图里的箭头画到了别的图上 | 两张图用了同一个 marker id | 每张图的 id 加前缀；`check_html.py` 会报 id 重复 |
| 无头浏览器截出的"浅色"其实是深色 | 无头浏览器跟随系统主题 | 用 `render_svg.py`（自己指定主题）；整页截图时显式指定配色 |
| 中文文件名在终端里显示成乱码 | Windows 控制台编码与 Python 隔离模式的组合问题 | 只影响显示；核对时看文件大小，或把输出写进 UTF-8 文件再读 |
| 历史版本越积越多 | 中途多次上传 | 全部自检通过后只上传一次 |
