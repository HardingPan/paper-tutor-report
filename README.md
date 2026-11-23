# paper-tutor-report

一个交互式论文共读 skill：把论文交给 agent，agent 分阶段讲解，你随时打断提问，讲完自动产出一份可归档的中文论文报告。

它是 [`paper-chat-report`](https://github.com/HardingPan/paper-chat-report) 的姊妹 skill，但采用独立的论文卡片与成稿契约：

| | 输入材料 | 讲解发生在 |
|---|---|---|
| `paper-chat-report` | 已导出的 role-labeled 对话 md | 会话之外，已结束 |
| `paper-tutor-report` | 论文本身（PDF / arXiv 链接） | 会话之内，正在进行 |

仓库包含两部分：

- `paper-tutor-report/`：真正可安装的 skill 目录
- `install.py` / `install.sh`：安装脚本，负责复制 skill 并安装核心依赖

## 快速安装

```bash
git clone git@github.com:HardingPan/paper-tutor-report.git
cd paper-tutor-report
python3 install.py --target qoder --upgrade
```

安装脚本默认行为：

- 自动探测 `~/.qoder/skills`、`~/.codex/skills`、`~/.claude/skills`、`~/.agents/skills`
- 探测到哪个就装到哪个；一个都没有时默认装到 `~/.qoder/skills`
- 自动安装核心依赖 `PyMuPDF`
- 复制后做一次脚本冒烟检查

装完重启 Qoder / Codex / Claude 让新 skill 生效。

常用变体：

```bash
python3 install.py --dest /path/to/skills --upgrade   # 自定义目录
python3 install.py --target qoder --skip-pip --upgrade  # 不装 pip 依赖
```

## 怎么用

安装并重启后，直接把论文交给 agent：

```text
用 paper-tutor-report 带我读这篇论文：/absolute/path/to/paper.pdf
```

也支持 arXiv：

```text
用 paper-tutor-report 讲解 https://arxiv.org/abs/2401.12345，我边听边问
```

之后的流程：

1. agent 抽取论文正文，建立会话工作目录
2. agent 给出分阶段阅读计划，等你确认或调整
3. agent 逐阶段讲解，每段留提问位；每轮合并重写 `paper-card.md`，只留主线、机制、证据和理解卡点
4. 讲完跑卡片门禁，核对缺口、槽位与密度
5. 从卡片展开报告，回原文补事实，输出到 `docs/papers/<slug>.md` 并校验

想直接发到语雀 / Notion / Obsidian，跟一句「顺手出个语雀版」即可。

## 产物

- 最终报告：`docs/papers/<slug>.md`
- 会话目录：`.tmp/analysis/paper-tutor-report/<slug>/`
  - `paper-card.md`：只记判断的论文卡，决定报告骨架与重点
  - `paper.txt`：论文正文抽取结果，提供事实与细节
  - `paper.meta.json` / `manifest.json`：元信息
  - `paper.pdf`：仅当从远程下载时生成

## 三件产物，三种密度

对话讲解要深、展开，用户卡住时可以换讲法；论文卡要极简，只保留重要判断；最终报告要重点突出，没参与共读的人也能读懂。

每讲完一个 stage，agent 合并重写整张卡，而不是追加讲解流水账。机制最多六张，证据最多五条，局限最多四条；槽位满了就合并或淘汰次要内容。这样既能在上下文压缩后保存主线，也不会把长讲稿一路复制进报告。

成稿时卡片决定重点，`paper.txt` 补事实。报告每节先给结论，机制用短段落讲因果，真正并列的信息才用表格；校验器约束结构、段落长度、篇幅和公式预算。

## 手动运行脚本

```bash
SKILL_DIR=~/.qoder/skills/paper-tutor-report
```

起会话（解析来源 + 抽正文 + 建卡片骨架）。日常用法是把 PDF 拖进对话，再把附件的本地路径传进来；`--expect-title` 用来校验脚本抽到的是不是同一篇：

```bash
python3 "$SKILL_DIR/scripts/start_paper_tutor_session.py" \
  --root . \
  --source "/absolute/path/to/paper.pdf" \
  --expect-title "Attention Is All You Need" \
  --json
```

`--source` 也接受 arXiv id、arXiv `abs`/`pdf` 链接、直接 PDF URL。

兜底入口：PDF 是扫描版、脚本抽不出文本，但 agent 已能从附件读到正文时，从纯文本起会话：

```bash
python3 "$SKILL_DIR/scripts/start_paper_tutor_session.py" \
  --root . \
  --text-file ./incoming.txt \
  --json
```

成稿前门禁：

```bash
python3 "$SKILL_DIR/scripts/check_paper_card.py" \
  --card ".tmp/analysis/paper-tutor-report/<slug>/paper-card.md" \
  --require-pass
```

校验最终报告：

```bash
python3 "$SKILL_DIR/scripts/validate_paper_report.py" \
  --report "docs/papers/<slug>.md" \
  --require-pass
```

平台增强输出：

```bash
python3 "$SKILL_DIR/scripts/enhance_report_format.py" \
  --input "docs/papers/<slug>.md" \
  --output "docs/papers/<slug>-enhanced.md" \
  --platform yuque
```

## 依赖

核心依赖只有 `PyMuPDF`（PDF 正文抽取）。如果系统装了 `pdftotext`，抽取失败时会自动回退。

扫描版或加密 PDF 抽不出文本时，skill 会明确告知，不会静默降级。

## 目录结构

```text
paper-tutor-report/
├── SKILL.md
├── references/
│   ├── report-contract.md      # 卡片到报告的映射、成稿结构与硬约束
│   ├── teaching-playbook.md    # 讲解节奏与深度控制
│   └── platform-formats.md     # 平台增强格式说明
├── scripts/
│   ├── start_paper_tutor_session.py
│   ├── check_paper_card.py
│   ├── validate_paper_report.py
│   ├── enhance_report_format.py
│   └── paper_tutor_common.py
└── requirements.txt
```

## License

MIT
