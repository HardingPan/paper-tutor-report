#!/usr/bin/env python3
"""Start a paper-tutor-report walkthrough session: resolve the paper, extract text, scaffold notes."""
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
COVERAGE_ITEMS = [
    "2.1 问题背景",
    "2.2 研究现状与局限",
    "2.3 核心研究问题",
    "3. 核心贡献",
    "4. 整体主线",
    "5. 方法总览与系统分解",
    "6. 方法详解",
    "7. 图表与实验解读",
    "8. 局限与边界",
]

NOTES_TEMPLATE = """# Session Notes: {title}

- slug: `{slug}`
- source: `{source}`
- paper text: `paper.txt`（{char_count} chars / {page_count} pages）
- started: {started}

## Reading Plan

<!-- 阶段 1 写入：4-7 个 stage，讲完一个勾一个 -->

- [ ] S1 待填写

## Contract Coverage

<!-- 每讲完一个 stage，勾选本轮已经攒够材料的契约小节 -->
<!-- 用户主动不看的小节，勾上并在行尾标注 (用户主动跳过) -->

{coverage}

## Stage Notes

<!-- 每讲完一个 stage 追加一节，格式见下面示例，讲完就删掉示例 -->

### S0 示例（讲完第一个 stage 后删除本节）

#### 讲解要点
- 用陈述句记结论，不要记"讲了什么"

#### 用户提问与澄清
- Q: 用户原话问题
  A: 澄清结论，注明依据（论文第几节 / paper.txt 哪段）

#### 公式卡片
- $z_t = E_\\theta(o_t)$：编码器把观测压成潜状态，适配阶段冻结 $\\theta$

#### 图表线索
- [[FIG:1|系统总览：三阶段数据流]]

#### 待核对
- [ ] 需要回原文确认的点
"""


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Start a paper-tutor-report session (resolve source, extract text, scaffold session notes)."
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
    parser.add_argument("--force", action="store_true", help="Overwrite existing session notes")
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


def build_notes(title: str, slug: str, source: str, char_count: int, page_count: int) -> str:
    coverage = "\n".join(f"- [ ] {item}" for item in COVERAGE_ITEMS)
    return NOTES_TEMPLATE.format(
        title=title or slug,
        slug=slug,
        source=source,
        char_count=char_count,
        page_count=page_count,
        started=dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
        coverage=coverage,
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
        "notes_path": "",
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

    notes_path = session_dir / "session-notes.md"
    payload["notes_path"] = str(notes_path)
    if notes_path.exists() and not args.force:
        payload["warnings"].append("session notes already exist; kept as-is (use --force to reset)")
    else:
        notes_path.write_text(
            build_notes(title, slug, source_label, char_count, extraction["page_count"]),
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
            print(f"notes: {payload['notes_path']}")
            print(f"paper text: {payload['paper_txt']} ({payload['char_count']} chars)")
            print(f"report target: {payload['report_path']}")
        for warning in payload["warnings"]:
            print(f"warning: {warning}")

    return 0 if payload["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
