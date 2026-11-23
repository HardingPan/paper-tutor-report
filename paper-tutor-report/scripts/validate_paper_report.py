#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Sequence


REQUIRED_SECTIONS = [
    "## 1. 问题",
    "## 2. 核心思路",
    "## 3. 方法",
    "## 4. 证据",
    "## 5. 容易误解的点",
    "## 6. 局限与开放问题",
]
STALE_HEADINGS = [
    "## 0. 阅读入口",
    "## 5. 方法总览与系统分解",
    "## 6. 方法详解",
    "## 7. 图表与实验解读",
    "## 9. 结论",
    "## 10. 参考链接",
    "建议插图",
    "公式速查",
    "公式汇总",
]
PLACEHOLDER_PATTERNS = [
    re.compile(r"\bTODO\b", re.IGNORECASE),
    re.compile(r"\bTBD\b", re.IGNORECASE),
    re.compile(r"在这里"),
    re.compile(r"待补"),
    re.compile(r"待写"),
    re.compile(r"待填写"),
]
TRANSCRIPT_LEAK_PATTERNS = [
    re.compile(r"^\s*####\s+.+said:\s*$", re.IGNORECASE | re.MULTILINE),
    re.compile(r"\b(You|ChatGPT|Claude|Gemini) said\b", re.IGNORECASE),
    re.compile(r"^\s*[QA][:：]\s", re.MULTILINE),
    re.compile(r"用户(问|追问|提问)"),
    re.compile(r"刚才(我|我们)?讲"),
    re.compile(r"我刚(才)?说"),
    re.compile(r"上面(我|我们)(讲|说)"),
]
TABLE_SEPARATOR_RE = re.compile(r"^\|\s*[-: ]+\|\s*[-|: ]+$")
SUBHEADING_RE = re.compile(r"^###\s+(?P<number>\d+\.\d+)\b")
MARKER_RE = re.compile(r"\[\[(?:FIG|TAB):[A-Za-z0-9.]+\|[^\]]*\]\]")
INLINE_MATH_RE = re.compile(r"\$[^$\n]+\$")
NON_RENDERING_MATH = [
    (re.compile(r"(?m)^\s*\\\[\s*$"), r"\[ ... \]", "$$ ... $$"),
    (re.compile(r"\\\([^\n]*?\\\)"), r"\( ... \)", "$ ... $"),
    (re.compile(r"(?m)^\s*```(?:latex|tex)\s*$"), "fenced latex block", "$$ ... $$"),
]

BODY_TARGET = 10000
BODY_MAX = 12000
BODY_MIN = 3000
PARAGRAPH_MAX = 300
BLOCK_MATH_MAX = 6


def count_cjk(text: str) -> int:
    return sum(1 for char in text if "\u4e00" <= char <= "\u9fff")


def visible_len(text: str) -> int:
    return len(INLINE_MATH_RE.sub("", MARKER_RE.sub("", text)).strip())


def classify(lines: list[str]) -> list[tuple[str, str]]:
    """Tag each line as code / math / blank / heading / table / list / quote / prose."""
    tagged: list[tuple[str, str]] = []
    in_code = in_math = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            tagged.append(("code", line))
            continue
        if in_code:
            tagged.append(("code", line))
            continue
        if stripped == "$$":
            in_math = not in_math
            tagged.append(("math", line))
            continue
        if in_math:
            tagged.append(("math", line))
            continue
        if not stripped:
            kind = "blank"
        elif stripped.startswith("#"):
            kind = "heading"
        elif stripped.startswith("|"):
            kind = "table"
        elif re.match(r"^([-*+]|\d+\.)\s", stripped):
            kind = "list"
        elif stripped.startswith(">"):
            kind = "quote"
        else:
            kind = "prose"
        tagged.append((kind, line))
    return tagged


def long_paragraphs(tagged: list[tuple[str, str]]) -> list[tuple[int, str]]:
    """Prose and quote paragraphs (consecutive lines) and single list items longer than the cap."""
    found: list[tuple[int, str]] = []
    buffer: list[str] = []
    buffer_kind = ""

    def flush() -> None:
        if buffer:
            joined = " ".join(item.strip().lstrip(">").strip() for item in buffer)
            if visible_len(joined) > PARAGRAPH_MAX:
                found.append((visible_len(joined), joined))
        buffer.clear()

    for kind, line in tagged:
        if kind in ("prose", "quote"):
            if buffer and kind != buffer_kind:
                flush()
            buffer_kind = kind
            buffer.append(line)
            continue
        flush()
        if kind == "list":
            body = re.sub(r"^\s*([-*+]|\d+\.)\s", "", line)
            if visible_len(body) > PARAGRAPH_MAX:
                found.append((visible_len(body), body))
    flush()
    return found


def section_blocks(lines: list[str], prefix: str) -> list[tuple[str, list[str]]]:
    """Split into blocks starting at headings with the given prefix (e.g. '## ' or '### ')."""
    blocks: list[tuple[str, list[str]]] = []
    for line in lines:
        if line.startswith(prefix) or (prefix == "### " and line.startswith("## ")):
            blocks.append((line.strip(), []))
        elif blocks:
            blocks[-1][1].append(line)
    return blocks


def first_content_line(lines: list[str]) -> str:
    for line in lines:
        if line.strip():
            return line.strip()
    return ""


def is_lead(line: str) -> bool:
    return line.startswith(">") or line.startswith("**")


def validate_report(report_path: Path) -> dict[str, object]:
    report_path = report_path.resolve()
    if not report_path.exists():
        return {"passed": False, "issues": [f"report not found: {report_path}"], "warnings": [], "stats": {}}

    text = report_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    tagged = classify(lines)
    issues: list[str] = []
    warnings: list[str] = []

    headings = [line.strip() for kind, line in tagged if kind == "heading"]
    for required in REQUIRED_SECTIONS:
        if not any(heading.startswith(required) for heading in headings):
            issues.append(f"missing section: {required}")
    for stale in STALE_HEADINGS:
        if any(stale in heading for heading in headings):
            issues.append(f"stale heading from the old contract: {stale}")

    title_index = next((i for i, line in enumerate(lines) if line.startswith("# ")), None)
    if title_index is None:
        issues.append("missing '# 标题' line")
    elif not first_content_line(lines[title_index + 1 :]).startswith(">"):
        issues.append("the title must be followed by the one-line thesis blockquote")

    major = [(h, body) for h, body in section_blocks(lines, "## ") if h.startswith("## ")]
    for heading, body in major:
        if not any(heading.startswith(required) for required in REQUIRED_SECTIONS):
            continue
        if not is_lead(first_content_line(body)):
            issues.append(f"section does not open with a one-line conclusion (> or **): {heading}")

    in_method = False
    for heading, body in section_blocks(lines, "### "):
        if heading.startswith("## "):
            in_method = heading.startswith("## 3.")
            continue
        if not in_method:
            continue
        match = SUBHEADING_RE.match(heading)
        if not match or not match.group("number").startswith("3."):
            issues.append(f"subsection under '## 3. 方法' should be numbered 3.x: {heading}")
        if not is_lead(first_content_line(body)):
            issues.append(f"mechanism subsection does not open with a one-line conclusion (> or **): {heading}")

    for length, paragraph in long_paragraphs(tagged):
        issues.append(f"paragraph is {length} chars (max {PARAGRAPH_MAX}); split it or turn it into a list/table: {paragraph[:30]}...")

    for pattern in PLACEHOLDER_PATTERNS:
        if pattern.search(text):
            issues.append(f"placeholder text detected: /{pattern.pattern}/")
    for pattern in TRANSCRIPT_LEAK_PATTERNS:
        if pattern.search(text):
            issues.append(f"session marker leaked into report: /{pattern.pattern}/")
    for pattern, found, replacement in NON_RENDERING_MATH:
        hits = len(pattern.findall(text))
        if hits:
            issues.append(f"math delimiter will not render: {hits}x {found} - use {replacement} instead")

    block_math = sum(1 for kind, line in tagged if kind == "math" and line.strip() == "$$") // 2
    if block_math > BLOCK_MATH_MAX:
        issues.append(f"{block_math} block formulas (max {BLOCK_MATH_MAX}); keep only the load-bearing ones")
    if block_math == 0 and not INLINE_MATH_RE.search(text):
        warnings.append("no math at all; fine only if the paper has no key formula")

    tables = sum(
        1
        for i in range(len(lines) - 1)
        if lines[i].strip().startswith("|") and TABLE_SEPARATOR_RE.match(lines[i + 1].strip())
    )
    if tables < 2:
        issues.append(f"{tables} table(s); expected at least the metadata table and the evidence table")

    core = next((body for heading, body in major if heading.startswith("## 2.")), [])
    core_kinds = {kind for kind, _ in classify(core)}
    if "code" not in core_kinds and "table" not in core_kinds:
        warnings.append("'## 2. 核心思路' has no flow diagram (code block) or flow table")

    if "http://" not in text and "https://" not in text:
        issues.append("report is missing a paper link")
    if not MARKER_RE.search(text):
        warnings.append("report has no [[FIG:n|...]] / [[TAB:n|...]] markers")

    body_chars = sum(len(line.strip()) for kind, line in tagged if kind not in ("blank", "heading"))
    if body_chars > BODY_MAX:
        issues.append(f"report body is {body_chars} chars (max {BODY_MAX}); cut analysis and background first")
    elif body_chars > BODY_TARGET:
        warnings.append(f"report body is {body_chars} chars, above the {BODY_TARGET} target")
    elif body_chars < BODY_MIN:
        warnings.append("report is short; check every card mechanism made it into section 3")
    cjk_count = count_cjk(text)
    if cjk_count < 300:
        issues.append("report contains too little Chinese content")

    return {
        "passed": not issues,
        "issues": issues,
        "warnings": warnings,
        "stats": {
            "body_chars": body_chars,
            "cjk_count": cjk_count,
            "tables": tables,
            "block_formulas": block_math,
            "figure_markers": len(MARKER_RE.findall(text)),
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate the final markdown report produced by paper-tutor-report.")
    parser.add_argument("--report", required=True, help="Path to docs/papers/<slug>.md")
    parser.add_argument("--json", action="store_true", help="Print JSON payload")
    parser.add_argument("--require-pass", action="store_true", help="Exit 2 if validation fails")
    args = parser.parse_args(argv)

    payload = validate_report(Path(args.report))
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(f"passed: {payload['passed']}")
        print(f"issues: {len(payload['issues'])}")
        for issue in payload["issues"]:
            print(f"- {issue}")
        if payload["warnings"]:
            print(f"warnings: {len(payload['warnings'])}")
            for warning in payload["warnings"]:
                print(f"- {warning}")
        print(f"stats: {payload['stats']}")

    if args.require_pass and not payload["passed"]:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
