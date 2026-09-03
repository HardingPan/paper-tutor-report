---
name: paper-tutor-report
version: 0.1.0
description: Runs an interactive paper walkthrough from the start - the agent teaches the paper stage by stage, answers the user's follow-up questions, logs each stage to disk, then writes a standalone Chinese paper report. Use when the user hands over a paper (PDF dragged in as an attachment, local PDF path, arXiv link, or PDF URL) and wants it explained or read together, or mentions 带我读论文, 讲解这篇论文, 精读, 共读, 边读边问, 读完出报告, paper-tutor-report. For an already-finished chat transcript exported to markdown, use paper-chat-report instead.
---

# Paper Tutor Report

这个 skill 覆盖一次完整的论文共读会话：

- 用户交出一篇论文（通常是直接拖进对话的 PDF 附件，也支持本地路径 / arXiv 链接 / PDF URL）
- agent 主导讲解，分阶段推进，不一次倒完
- 用户随时打断提问，agent 就地澄清
- 讲完自动成稿为一份可单独阅读、可归档的中文论文报告

它和 `paper-chat-report` 是同一份成稿契约的两个入口：

| | 输入材料 | 讲解发生在 |
|---|---|---|
| `paper-chat-report` | 已导出的 role-labeled 对话 md | 会话之外，已结束 |
| `paper-tutor-report` | 论文本身 | 会话之内，正在进行 |

如果用户手里已经有对话导出文件，用 `paper-chat-report`，不要用这个 skill。

## 核心约束：边讲边落盘

会话上下文会被压缩。长会话里早期讲过的细节——某个公式每一项的含义、用户在第 3 阶段的追问、当时澄清出的结论——到成稿时很可能已经不在上下文里了。

因此这是硬流程，不是建议：

- **每讲完一个 stage，立刻把该 stage 的笔记追加进 `session-notes.md`**
- 不要攒到最后一起写
- 成稿时以 `session-notes.md` + `paper.txt` 为事实来源，而不是以"我还记得的部分"

如果发现某个 stage 的笔记缺失或过于稀薄，回读 `paper.txt` 对应部分补齐，不要凭印象编。

## 适用边界

适合：

- 用户想被讲解一篇论文，边听边问
- 论文有可获取的原文（PDF 或可下载链接）
- 希望最终留下一份中文报告而不是聊天记录

不适合：

- 只想要一句话摘要或速览（直接回答即可，不必起会话）
- 用户已有对话导出（用 `paper-chat-report`）
- 想生成 reviewer 风格评审意见
- 拿不到原文，只有标题（先和用户确认来源，不要靠记忆讲解）

## 主要输出

默认输出到当前仓库：

- 最终报告：`docs/papers/<slug>.md`
- 会话工作目录：`.tmp/analysis/paper-tutor-report/<slug>/`

工作目录包含：

- `manifest.json`：会话元信息、路径、来源
- `paper.txt`：论文正文抽取结果（事实纠偏来源）
- `paper.meta.json`：标题、作者、页数、来源类型
- `paper.pdf`：仅当从远程下载时生成（附件/本地路径不拷贝，指向原位置）
- `session-notes.md`：**共读过程的落盘笔记，成稿的第一来源**

## 工作流

下面命令中的 `<skill-dir>` 指安装后的 skill 根目录，例如：

- `~/.qoder/skills/paper-tutor-report`
- `~/.codex/skills/paper-tutor-report`
- `~/.claude/skills/paper-tutor-report`

### 阶段 0：起会话

**默认路径：用户把 PDF 拖进对话作为附件。**这种情况下正文已经在上下文里，但**仍然要跑起会话命令**——`paper.txt` 落盘才能在上下文被压缩后继续核对事实。把附件的本地路径作为 `--source`，并把你从附件里读到的标题传给 `--expect-title` 做一致性校验：

```bash
python3 <skill-dir>/scripts/start_paper_tutor_session.py \
  --root . \
  --source "/absolute/path/to/paper.pdf" \
  --expect-title "Attention Is All You Need" \
  --json
```

`--source` 支持本地 PDF、arXiv `abs` 链接、arXiv `pdf` 链接、直接 PDF URL。

返回的 JSON 里带 `slug`、`session_dir`、`notes_path`、`paper_txt`、`char_count`、`title_match`。后续命令都用这里的 `slug`。

### 阶段 0 校验：开讲前必须过的四项

拿到 JSON 后逐项核对，**任何一项不过就先问用户，不要开讲**：

1. `error` 为空。非空说明来源没拿到，直接把错误原文告诉用户。
2. `char_count` ≥ 4000，且 `warnings` 里没有 `extracted only ... chars`。过短说明是扫描版/加密 PDF，或兜底路径下转写不完整。
3. 没有 `title mismatch` 警告。有则说明脚本抽到的论文和用户交过来的不是同一篇（常见于路径传错、或沿用了上一篇的路径）。
4. `title` 读起来像真标题。标题决定报告文件名，**把 `title` 和 `slug` 报给用户确认**；错了用 `--slug` 覆盖重跑。

### 阶段 0 兜底：拿不到可用 PDF 时

按顺序试，不要跳步，也不要静默降级：

1. **没有附件也没有链接** → 停下来要来源。不要凭记忆讲解，也不要拿标题去搜。
2. **附件在，但脚本抽不出文本**（扫描版 PDF，而你在上下文里能读到正文）→ 把上下文里的论文正文写进一个临时 txt，再用 `--text-file` 起会话：

```bash
python3 <skill-dir>/scripts/start_paper_tutor_session.py \
  --root . \
  --text-file .tmp/analysis/paper-tutor-report/_incoming.txt \
  --expect-title "论文标题" \
  --json
```

   走这条路时 `source_kind` 会是 `provided_text`，`page_count` 为 0。**必须明确告诉用户走了兜底路径**，因为 `paper.txt` 的完整度取决于你转写了多少，成稿时的事实核对会比正常路径弱。
3. **两条都不通** → 告诉用户当前拿不到可靠原文，让用户决定换来源还是放弃，不要硬讲。

### 阶段 1：给阅读计划

读 `paper.txt` 的结构（标题、章节、图表标号），产出一个分阶段讲解计划，写进 `session-notes.md` 的 `## Reading Plan`。

计划建议 4-7 个 stage，典型划分：

1. 问题与动机
2. 相关工作的局限
3. 方法总览与主线
4. 方法细节与关键公式
5. 实验与证据
6. 局限与延伸

把计划发给用户，问一句要不要调整顺序或详略。**用户确认或调整后再开始讲。**

### 阶段 2：分阶段讲解

每个 stage 一个回合，按 `references/teaching-playbook.md` 的节奏讲。

一个 stage 的闭环：

1. 讲这个 stage 的内容（一次只讲一个 stage）
2. 结尾留提问位，明确告诉用户可以追问
3. 回答用户追问，必要时回读 `paper.txt` 核对
4. **把这个 stage 的笔记追加进 `session-notes.md`**
5. 勾掉 `## Reading Plan` 里对应项，并勾选 `## Contract Coverage` 里这个 stage 已经攒够材料的契约小节
6. 再进入下一个 stage

`## Contract Coverage` 只跟踪需要讲解材料的 9 个小节（2.1 到 8）。第 0、1、9、10 节（阅读入口、基本信息、结论、参考链接）在成稿时按 `paper.meta.json` 和全文直接写，不需要勾。

用户明确表示不关心某个小节时，勾上并在行尾标注 `(用户主动跳过)`，门禁会放行并单独列出。

用户如果自己提出想跳到某节、或想深挖某个公式，按用户走，回来补勾计划项即可。

### 阶段 3：成稿前门禁

在写报告之前跑一次覆盖度检查：

```bash
python3 <skill-dir>/scripts/check_session_coverage.py \
  --notes ".tmp/analysis/paper-tutor-report/<slug>/session-notes.md" \
  --json
```

它会报告：未勾选的契约小节、缺笔记或缺 `讲解要点` 的 stage、残留的示例节、公式卡片数量、图表线索数量、未勾掉的 `待核对` 项。

加 `--require-pass` 时门禁失败会以 exit code 2 退出，方便直接卡住流程。

如果有未覆盖项：

- 能从 `paper.txt` 补的，补讲一轮或直接补笔记
- 需要用户决定的（比如用户明确不关心实验细节），在笔记里标注"用户主动跳过"，然后继续

不要在门禁未处理的情况下直接成稿。

### 阶段 4：成稿与校验

按 `references/report-contract.md` 的结构写 `docs/papers/<slug>.md`，然后校验：

```bash
python3 <skill-dir>/scripts/validate_paper_report.py \
  --report "docs/papers/<slug>.md" \
  --require-pass
```

校验不通过就按 issue 修，改完重跑，直到通过。

校验器除了查结构和会话痕迹泄漏，还会**逐节查篇幅预算**。命令行输出的 `section budget:` 会把每节标成 `ok` 或 `OVER`，直接告诉你该压哪一节。砍的优先序见 `references/report-contract.md` 的「超预算时砍什么」。

如果用户要发到语雀 / Notion / Obsidian，再生成一份增强版：

```bash
python3 <skill-dir>/scripts/enhance_report_format.py \
  --input "docs/papers/<slug>.md" \
  --output "docs/papers/<slug>-enhanced.md" \
  --platform yuque
```

平台可选 `standard`、`yuque`、`notion`、`obsidian`，细节见 `references/platform-formats.md`。

## 讲解规则

- 一次只推进一个 stage，讲完停下来等用户
- 先讲 why（这一步要解决什么），再讲 how（具体怎么做）
- 公式必须逐项拆解：每一项是什么、为什么需要、去掉会怎样
- 不要把论文原文成段翻译过来，要重新组织成可听懂的解释
- 用户追问说明这里讲得不够，先补这里，不要急着推进
- 用户如果表达"这段我懂了/跳过"，就真的跳过，不要复述
- 遇到 `paper.txt` 里没有、需要外部背景才能讲的内容，明确说这是补充背景
- 不确定的地方直接说不确定，不要编造实验数字、超参、引用

## 笔记格式

`session-notes.md` 的 stage 小节追加在 `## Stage Notes` 下面，层级必须严格按这个格式（门禁脚本按这个层级解析，写错会被判成缺笔记）：

```markdown
### S3 方法总览与主线

#### 讲解要点
- 主线：观测 -> 编码 -> 动力学预测 -> 规划
- 关键设计选择：只学 dynamics，冻结 reward 头

#### 用户提问与澄清
- Q: 为什么不端到端微调？
  A: 数据量不够，端到端会过拟合 reward 噪声（论文 4.2 节实测）

#### 公式卡片
- $z_t = E_\theta(o_t)$：把高维观测压成潜状态，$\theta$ 在适配阶段冻结

#### 图表线索
- [[FIG:3|系统总览：三个阶段的数据流]]

#### 待核对
- [ ] 确认 planning horizon 具体取值
```

初始化脚本已经写好骨架和一个 `### S0 示例` 小节，**讲完第一个 stage 后要删掉这个示例节**，否则门禁不通过。

追加要求：

- 用户的追问和澄清结论必须记，这是最终报告里最有价值的部分
- 公式卡片用 LaTeX 记，不要记成 ASCII
- 图表线索直接用 `[[FIG:n|描述]]` / `[[TAB:n|描述]]` 标记，成稿时可以直接搬进正文
- `待核对` 用 checkbox，核对完就勾掉

## 成稿规则

- 报告必须是 standalone 文档，读者没参与过共读也能读懂
- **这是讲解文档，不是审稿意见**。全文预算 19000 字符，按节上限见 `references/report-contract.md`；共读里做的噪声重估、逐表精算、措辞矛盾比对，写进报告时只留结论句
- 不得自创契约外的顶级节；子节数量有上限，不要用“多开短子节”绕过预算
- 中文为主，英文术语、方法名、模块名、变量名保留
- `session-notes.md` 是解释材料来源，`paper.txt` 是事实纠偏来源；冲突时以 `paper.txt` 为准
- 把共读中用户追问带出的洞见吸收进正文，但要重写成书面表述
- 不能出现 `Q:`、`A:`、`用户问`、`我刚才讲的` 之类会话痕迹
- 公式嵌进方法小节，不单独设公式速查章节
- 图表用 `[[FIG:n|描述]]` 标记在正文合适位置，不在文末堆"建议插图"
- 共读中没覆盖、原文也没讲清的部分，明确标注信息不足，不要用套话填充
- 超预算时宁可砍分析，不砍机制：关键公式拆解、主结果表、图表标记都不能当减肥对象

完整结构定义和硬约束见 `references/report-contract.md`。

## Guardrails

- 不要跳过阶段 0 直接凭标题讲解论文
- 不要攒到最后才写 `session-notes.md`
- 不要在门禁有未处理项时直接成稿
- 不要把 stage 笔记原样拼成报告，报告要重新组织为"主线 + 机制 + 证据"
- 不要在 `paper.txt` 抽取失败时假装核对过原文
- 不要把报告写成审稿意见：共读时可以深入追究证据强弱，但报告里这部分只占 8. 局限与边界 的 2000 字符
- 不要一个回合塞进多个 stage，那样用户没有提问的机会
