---
name: paper-tutor-report
version: 0.2.0
description: Runs an interactive paper walkthrough from the start - the agent teaches the paper stage by stage, answers the user's follow-up questions, keeps a distilled paper card on disk, then writes a focused standalone Chinese paper report. Use when the user hands over a paper (PDF dragged in as an attachment, local PDF path, arXiv link, or PDF URL) and wants it explained or read together, or mentions 带我读论文, 讲解这篇论文, 精读, 共读, 边读边问, 读完出报告, paper-tutor-report. For an already-finished chat transcript exported to markdown, use paper-chat-report instead.
---

# Paper Tutor Report

一次完整的论文共读：用户交出论文 → agent 分阶段讲解、用户随时追问 → 最后出一份中文报告。

## 三件产物，三种密度

这是整个 skill 的设计核心，其余规则都从这里推出来：

| 产物 | 给谁看 | 密度 | 怎么写 |
|---|---|---|---|
| **讲解**（对话里） | 正在学的用户 | 深、展开、可以绕路 | 每个 stage 讲透，换讲法直到用户懂 |
| **论文卡** `paper-card.md` | 未来的 agent（上下文压缩后） | 极简、只记判断 | 每个 stage 后**合并重写**，槽位有上限 |
| **报告** `docs/papers/<slug>.md` | 没参与共读的读者 | 重点突出、可扫读 | 从卡片展开，细节从 `paper.txt` 补 |

最容易犯的错是让密度从左往右"漏"：把讲解原样记进笔记，再把笔记原样拼成报告——结果报告和讲稿一样长、一样平。卡片就是那道闸：**讲解再长，卡片只留判断；报告再细，骨架只来自卡片**。

卡片记的是"这篇论文什么重要、为什么、哪里难懂"，不是"我讲了什么"。事实（公式、数字、超参）不用往卡片上抄，`paper.txt` 一直在磁盘上。

## 适用边界

适合：用户想被讲解一篇论文、边听边问，有可获取的原文，想留下一份中文报告。

不适合：

- 只想要一句话摘要或速览——直接回答，不必起会话
- 用户已有对话导出——用 `paper-chat-report`
- 想要 reviewer 风格评审意见
- 拿不到原文、只有标题——先和用户确认来源，不要靠记忆讲解

## 输出

- 最终报告：`docs/papers/<slug>.md`
- 会话目录：`.tmp/analysis/paper-tutor-report/<slug>/`
  - `paper.txt`：论文正文抽取（事实来源）
  - `paper-card.md`：论文卡（判断来源）
  - `paper.meta.json`、`manifest.json`：元信息
  - `paper.pdf`：仅远程下载时生成

## 工作流

命令中的 `<skill-dir>` 指 skill 根目录，例如 `~/.qoder/skills/paper-tutor-report`。

### 阶段 0：起会话

**默认路径：用户把 PDF 拖进对话作为附件。**即使正文已在上下文里也要跑这一步——`paper.txt` 落盘后，上下文压缩了也能回原文核对。

```bash
python3 <skill-dir>/scripts/start_paper_tutor_session.py \
  --root . \
  --source "/absolute/path/to/paper.pdf" \
  --expect-title "Attention Is All You Need" \
  --json
```

`--source` 支持本地 PDF、arXiv `abs` / `pdf` 链接、直接 PDF URL。返回 JSON 带 `slug`、`session_dir`、`card_path`、`paper_txt`、`char_count`、`title_match`。

开讲前逐项核对，**任何一项不过就先问用户**：

1. `error` 为空，否则把错误原文告诉用户
2. `char_count` ≥ 4000，且 `warnings` 里没有 `extracted only ... chars`（扫描版/加密 PDF）
3. 没有 `title mismatch` 警告（路径传错、沿用了上一篇）
4. 把 `title` 和 `slug` 报给用户确认；错了用 `--slug` 覆盖重跑

**拿不到可用 PDF 时**，按顺序试，不要静默降级：

1. 没有附件也没有链接 → 停下来要来源，不要凭记忆讲，也不要拿标题去搜
2. 附件在但脚本抽不出文本（扫描版，而你能在上下文里读到正文）→ 把正文写进临时 txt，用 `--text-file` 起会话，并**明确告诉用户走了兜底路径**，事实核对会更弱
3. 都不通 → 告诉用户拿不到可靠原文，让用户决定

### 阶段 1：阅读计划

按论文自己的结构切 4–7 个 stage（系统论文、理论论文、benchmark 论文切法不同），写进卡片 `## 进度`，发给用户确认或调整后再开讲。

### 阶段 2：分阶段讲解

一个 stage 的闭环：

1. 按 `references/teaching-playbook.md` 讲这个 stage，结尾给"本节要点"并留提问位
2. 回答追问，必要时回读 `paper.txt` 核对
3. **合并重写卡片**（见下节），勾掉 `## 进度` 对应项
4. 进入下一个 stage

用户想跳到某节、深挖某处、跳过某节，都按用户走。

### 阶段 3：卡片门禁

```bash
python3 <skill-dir>/scripts/check_paper_card.py \
  --card ".tmp/analysis/paper-tutor-report/<slug>/paper-card.md" \
  --require-pass
```

检查槽位是否填满、条数和行长是否超限、`待核对` 是否清零。不通过就改卡片——超限时合并或淘汰次要项，不要放宽。

### 阶段 4：成稿与校验

按 `references/report-contract.md` 从卡片展开写 `docs/papers/<slug>.md`，然后：

```bash
python3 <skill-dir>/scripts/validate_paper_report.py \
  --report "docs/papers/<slug>.md" \
  --require-pass
```

校验器查结构、每节首行结论、段落长度、篇幅上限、公式预算、会话痕迹。不通过就按 issue 修到通过。

用户要发到语雀 / Notion / Obsidian 时再生成增强版：

```bash
python3 <skill-dir>/scripts/enhance_report_format.py \
  --input "docs/papers/<slug>.md" \
  --output "docs/papers/<slug>-enhanced.md" \
  --platform yuque
```

平台可选 `standard`、`yuque`、`notion`、`obsidian`，见 `references/platform-formats.md`。

## 论文卡

起会话时脚本已经写好骨架。槽位和上限：

| 槽位 | 内容 | 上限 |
|---|---|---|
| `## 一句话` | 做了什么 + 凭什么成立 | ≤100 字 |
| `## 主线` | 问题 / 难点 / 洞察 / 做法 / 证据，各一行 | 每行 ≤100 字 |
| `## 机制` | `### M1 名称` + 解决 / 做法 / 去掉会怎样（+ 可选一条公式） | 1–6 张，每行 ≤120 字 |
| `## 证据` | 结论 ← 实验 ← 关键数字 + `[[FIG:n\|...]]` | 1–5 条，每条 ≤160 字 |
| `## 局限` | 论文自认的 + 共读中发现的 | ≤4 条 |
| `## 理解卡点` | `卡点：... → 讲通：...` | 不限，但只记真卡住的 |
| `## 待核对` | checkbox，核对完勾掉 | 成稿前清零 |

示例（机制卡）：

```markdown
### M2 soft survival weight
- 解决：硬终止 d∈{0,1} 是阶跃，"摔倒"的惩罚无法沿 BPTT 传回策略
- 做法：模型预测终止概率 d̂∈[0,1]，c_{t+1}=c_t(1-d̂) 连乘进 return
- 去掉会怎样：策略只在摔倒后才"知道"摔了，梯度里没有远离悬崖的信号
- 公式：$c_{t+1} = c_t(1-\hat d_{t+1})$
```

合并重写的规则：

- **改写，不追加**。讲完一个 stage，回头重读整张卡：主线因为新理解变清晰了就改主线，新机制比旧机制更关键就替换
- **满了就淘汰**。槽位到上限时，删掉最不承重的那条，而不是挤进第 N+1 条
- **记判断不记过程**。"BPTT 比 PPO 方差低，因为逐动作求导而非似然比估计"是判断；"讲了 BPTT 和 PPO 的区别"是过程
- **理解卡点必须记**。用户卡住的地方、最终奏效的讲法（比如"先把 POMDP 符号落到 G1 的具体物理量再讲"），这是报告第 5 节的来源，也是共读区别于自己读的价值
- 事实性细节（超参、表格数字）不抄上卡片，成稿时从 `paper.txt` 取

## 讲解规则

- 一次只推进一个 stage，讲完停下来等用户提问
- 先讲 why 再讲 how；抽象记号先落到具体物理量/具体例子，再上形式化
- 公式逐项拆：每项是什么、为什么需要、去掉会怎样
- 不成段翻译原文，重新组织成能听懂的解释
- 用户追问说明这里没讲够，先补这里，不急着推进
- 需要论文外背景时明说这是补充背景

## 成稿规则

- 报告骨架只来自卡片：机制卡 → 3.x 小节，证据 → 第 4 节表格，理解卡点 → 第 5 节
- 每节首行一句结论，细节排在后面；并列信息用表格
- standalone：读者没参与共读也能读懂，不出现 `Q:`、`A:`、`我刚才讲的` 之类会话痕迹
- 中文为主，英文术语保留；与 `paper.txt` 冲突时以原文为准
- 原文没交代的写"原文未说明"，不要用套话填充

## Guardrails

这三条出错补不回来：

- 不要攒到最后才写卡片——上下文压缩后，哪里重要、用户卡在哪就真的没了
- 不要把讲解原样抄进卡片——卡片一变成讲稿，报告必然冗长
- 不要在 `paper.txt` 抽取失败时假装核对过原文
