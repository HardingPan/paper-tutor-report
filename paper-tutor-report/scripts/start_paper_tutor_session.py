#!/usr/bin/env python3
"""Start a paper-tutor-report walkthrough session: resolve the paper, extract text, scaffold the paper card."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))

from paper_tutor_common import (  # noqa: E402
    REPORT_ROOT,
    SESSION_ROOT,
    download_pdf,
    extract_paper_text,
    guess_title,
    resolve_source,
    sanitize_text,
    slugify,
    write_json,
)

MIN_USEFUL_CHARS = 4000
TITLE_MATCH_MIN = 0.6
CARD_NAME = "paper-card.md"

CARD_TEMPLATE = """# Paper Card: {title}

- slug: `{slug}`
- source: `{source}`
- paper text: `paper.txt`（{char_count} chars / {page_count} pages）
- started: {started}

<!-- 这张卡是论文的"判断"，不是讲稿。每讲完一个 stage 合并重写，不要追加流水账。 -->
<!-- 槽位有上限：满了就淘汰最次要的一条，而不是继续加。细节留在 paper.txt。 -->

## 进度

- [ ] S1 待填写

## 一句话

<!-- ≤80 字：做了什么 + 凭什么成立 -->

## 主线

- 问题：
- 难点：
- 洞察：
- 做法：
- 证据：

## 机制

<!-- 1-6 张，按重要性排序。每张三行必填，公式可选（只放最关键的一条） -->

### M1 待填写
- 解决：
- 做法：
- 去掉会怎样：

## 证据

<!-- 1-5 条：结论 ← 实验 ← 关键数字，附图表标记 [[FIG:n|...]] / [[TAB:n|...]] -->

## 局限

<!-- ≤4 条，含论文自认的和共读中发现的 -->

## 理解卡点

<!-- 用户卡住的地方 + 最终讲通的说法：- 卡点：... → 讲通：... -->
<!-- 成稿时写成"容易误解的点"，这是共读独有的价值 -->

## 待核对

<!-- - [ ] 需要回原文确认的点；核对完勾掉，原文没写的标"原文未说明"再勾 -->
"""


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Start a paper-tutor-report session (resolve source, extract text, scaffold the paper card)."
    )
    parser.add_argument("--root", default=".", help="Repository root where docs/papers and .tmp live")
    parser.add_argument(
        "--source",
        help="Paper source: local PDF path, arXiv id, arXiv abs/pdf link, or direct PDF URL",
    )
    parser.add_argument(
        "--text-file",
        help="Fallback: build the session from already-extracted paper text instead of a PDF",
    )
    parser.add_argument(
        "--expect-title",
        help="Title the agent expects; warns when the extracted paper does not match it",
    )
    parser.add_argument("--slug", help="Override the derived slug")
    parser.add_argument("--force", action="store_true", help="Overwrite an existing paper card")
    parser.add_argument("--json", action="store_true", help="Print JSON payload")
    args = parser.parse_args(argv)
    if not args.source and not args.text_file:
        parser.error("provide --source (pdf path / arxiv id / url) or --text-file")
    return args


def load_provided_text(path: Path) -> dict[str, Any]:
    """Shape already-extracted text like an extract_paper_text result so the tail stays shared."""
    return {
        "text": sanitize_text(path.read_text(encoding="utf-8", errors="replace")),
        "tool": "provided-text",
        "page_count": 0,
        "metadata": {},
        "layout_title": "",
        "error": "",
    }


def title_overlap(expected: str, actual: str) -> float:
    """Fraction of the expected title's words that survive in the extracted title."""

    def tokens(value: str) -> set[str]:
        parts = re.split(r"[^0-9a-z\u4e00-\u9fff]+", value.lower())
        return {part for part in parts if len(part) > 1}

    want = tokens(expected)
    got = tokens(actual)
    if not want or not got:
        return 0.0
    return len(want & got) / len(want)


def build_card(title: str, slug: str, source: str, char_count: int, page_count: int) -> str:
    return CARD_TEMPLATE.format(
        title=title or slug,
        slug=slug,
        source=source,
        char_count=char_count,
        page_count=page_count,
        started=dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
    )


def start_session(args: argparse.Namespace) -> dict[str, Any]:
    root = Path(args.root).expanduser().resolve()
    source_label = args.source or f"attachment text: {Path(args.text_file).name}"
    payload: dict[str, Any] = {
        "ok": False,
        "slug": "",
        "title": "",
        "source": source_label,
        "source_kind": "",
        "session_dir": "",
        "card_path": "",
        "paper_txt": "",
        "report_path": "",
        "char_count": 0,
        "page_count": 0,
        "extract_tool": "",
        "title_match": None,
        "warnings": [],
        "error": "",
    }

    resolved: dict[str, Any] = {}
    if args.text_file:
        payload["source_kind"] = "provided_text"
    else:
        resolved = resolve_source(args.source)
        payload["source_kind"] = resolved["kind"]
        if resolved["error"]:
            payload["error"] = resolved["error"]
            return payload

    with tempfile.TemporaryDirectory(prefix="paper-tutor-") as staging:
        downloaded = False
        pdf_path: Path | None = None

        if args.text_file:
            text_path = Path(args.text_file).expanduser()
            if not text_path.is_file():
                payload["error"] = f"--text-file not found: {text_path}"
                return payload
            extraction = load_provided_text(text_path)
            stem = text_path.stem
        elif resolved["kind"] == "local_pdf":
            pdf_path = Path(resolved["path"])
            extraction = extract_paper_text(pdf_path)
            stem = pdf_path.stem
        else:
            staged_pdf = Path(staging) / "paper.pdf"
            download = download_pdf(resolved["url"], staged_pdf)
            if download["error"]:
                payload["error"] = download["error"]
                return payload
            pdf_path = staged_pdf
            downloaded = True
            extraction = extract_paper_text(pdf_path)
            stem = pdf_path.stem

        text = extraction["text"]
        payload["extract_tool"] = extraction["tool"]
        payload["page_count"] = extraction["page_count"]
        if not text.strip():
            payload["error"] = f"failed to extract text from {pdf_path or args.text_file}: {extraction['error']}"
            return payload

        title = guess_title(text, extraction["metadata"], extraction.get("layout_title", ""))
        slug = args.slug or slugify(title or stem, fallback=slugify(stem))
        session_dir = root / SESSION_ROOT / slug
        session_dir.mkdir(parents=True, exist_ok=True)
        (root / REPORT_ROOT).mkdir(parents=True, exist_ok=True)

        paper_txt = session_dir / "paper.txt"
        paper_txt.write_text(text, encoding="utf-8")
        if downloaded and pdf_path is not None:
            shutil.copy2(pdf_path, session_dir / "paper.pdf")

    char_count = len(text)
    payload.update(
        {
            "slug": slug,
            "title": title,
            "session_dir": str(session_dir),
            "paper_txt": str(paper_txt),
            "char_count": char_count,
            "report_path": str(root / REPORT_ROOT / f"{slug}.md"),
        }
    )

    write_json(
        session_dir / "paper.meta.json",
        {
            "title": title,
            "metadata": extraction["metadata"],
            "page_count": extraction["page_count"],
            "char_count": char_count,
            "extract_tool": extraction["tool"],
            "extract_error": extraction["error"],
            "source": source_label,
            "source_kind": payload["source_kind"],
        },
    )
    write_json(
        session_dir / "manifest.json",
        {
            "skill": "paper-tutor-report",
            "slug": slug,
            "title": title,
            "root": str(root),
            "session_dir": str(session_dir),
            "report_path": str(root / REPORT_ROOT / f"{slug}.md"),
            "started": dt.datetime.now().isoformat(timespec="seconds"),
        },
    )

    card_path = session_dir / CARD_NAME
    payload["card_path"] = str(card_path)
    if card_path.exists() and not args.force:
        payload["warnings"].append("paper card already exists; kept as-is (use --force to reset)")
    else:
        card_path.write_text(
            build_card(title, slug, source_label, char_count, extraction["page_count"]),
            encoding="utf-8",
        )

    if args.expect_title:
        overlap = title_overlap(args.expect_title, title)
        payload["title_match"] = round(overlap, 2)
        if overlap < TITLE_MATCH_MIN:
            payload["warnings"].append(
                f"title mismatch: expected \"{args.expect_title}\" but extracted \"{title}\" "
                f"({overlap:.0%} word overlap); confirm this file is the paper the user handed over"
            )

    if char_count < MIN_USEFUL_CHARS:
        cause = (
            "the pasted text looks truncated"
            if payload["source_kind"] == "provided_text"
            else "likely a scanned or protected pdf"
        )
        payload["warnings"].append(
            f"extracted only {char_count} chars; {cause} - confirm the source with the user before teaching"
        )
    if extraction["error"]:
        payload["warnings"].append(f"extraction fallback note: {extraction['error']}")

    payload["ok"] = True
    return payload


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    payload = start_session(args)

    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if payload["error"]:
            print(f"error: {payload['error']}")
        else:
            print(f"slug: {payload['slug']}")
            print(f"title: {payload['title']}")
            print(f"source kind: {payload['source_kind']}")
            print(f"session dir: {payload['session_dir']}")
            print(f"card: {payload['card_path']}")
            print(f"paper text: {payload['paper_txt']} ({payload['char_count']} chars)")
            print(f"report target: {payload['report_path']}")
        for warning in payload["warnings"]:
            print(f"warning: {warning}")

    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
