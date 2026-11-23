#!/usr/bin/env python3
"""Gate before writing the report: is the paper card filled, distilled and within its caps?"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Sequence

COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
CHECKBOX_RE = re.compile(r"^\s*-\s*\[(?P<mark>[ xX])\]\s*(?P<label>.+?)\s*$")
BULLET_RE = re.compile(r"^\s*-\s+(?P<body>.*?)\s*$")
KEYED_RE = re.compile(r"^(?P<key>[^：:]{1,8})[：:]\s*(?P<value>.*)$")
MARKER_RE = re.compile(r"\[\[(?:FIG|TAB):[A-Za-z0-9.]+\|[^\]]*\]\]")
MATH_RE = re.compile(r"\$[^$]+\$")
PLACEHOLDER = "待填写"

ONE_LINER_MAX = 100
SPINE_KEYS = ["问题", "难点", "洞察", "做法", "证据"]
SPINE_LINE_MAX = 100
MECHANISM_MIN, MECHANISM_MAX = 1, 6
MECHANISM_KEYS = ["解决", "做法", "去掉会怎样"]
MECHANISM_LINE_MAX = 120
EVIDENCE_MIN, EVIDENCE_MAX = 1, 5
EVIDENCE_LINE_MAX = 160
LIMIT_MAX = 4
CARD_WARN_CHARS = 4500
CARD_MAX_CHARS = 6000


def visible_len(text: str) -> int:
    """Length a reader has to wade through: figure markers and math do not count."""
    return len(MATH_RE.sub("", MARKER_RE.sub("", text)).strip())


def split_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = ""
    for line in text.splitlines():
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
        elif current:
            sections[current].append(line)
    return sections


def bullets(lines: list[str]) -> list[str]:
    found = []
    for line in lines:
        match = BULLET_RE.match(line)
        if match and match.group("body"):
            found.append(match.group("body"))
    return found


def keyed(lines: list[str]) -> dict[str, str]:
    values: dict[str, str] = {}
    for body in bullets(lines):
        match = KEYED_RE.match(body)
        if match:
            values[match.group("key").strip()] = match.group("value").strip()
    return values


def parse_mechanisms(lines: list[str]) -> list[dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    for line in lines:
        if line.startswith("### "):
            cards.append({"name": line[4:].strip(), "lines": []})
        elif cards:
            cards[-1]["lines"].append(line)
    return cards


def check_card(card_path: Path) -> dict[str, Any]:
    if not card_path.exists():
        return {"passed": False, "issues": [f"paper card not found: {card_path}"], "warnings": [], "stats": {}}

    text = COMMENT_RE.sub("", card_path.read_text(encoding="utf-8"))
    sections = split_sections(text)
    issues: list[str] = []
    warnings: list[str] = []

    for name in ["进度", "一句话", "主线", "机制", "证据", "局限", "理解卡点", "待核对"]:
        if name not in sections:
            issues.append(f"card section missing: ## {name}")

    progress = [CHECKBOX_RE.match(line) for line in sections.get("进度", [])]
    progress = [match for match in progress if match]
    if not progress or any(PLACEHOLDER in match.group("label") for match in progress):
        issues.append("进度 still holds the placeholder; write the reading plan and confirm it with the user")
    for match in progress:
        if match.group("mark").lower() != "x":
            warnings.append(f"stage not finished: {match.group('label')}")

    one_liner = " ".join(line.strip() for line in sections.get("一句话", []) if line.strip())
    if not one_liner:
        issues.append("一句话 is empty")
    elif visible_len(one_liner) > ONE_LINER_MAX:
        issues.append(f"一句话 is {visible_len(one_liner)} chars (max {ONE_LINER_MAX}); it is a thesis, not a summary")

    spine = keyed(sections.get("主线", []))
    for key in SPINE_KEYS:
        value = spine.get(key, "")
        if not value:
            issues.append(f"主线 is missing '{key}'")
        elif visible_len(value) > SPINE_LINE_MAX:
            issues.append(f"主线 '{key}' is {visible_len(value)} chars (max {SPINE_LINE_MAX}); keep one claim per line")

    mechanisms = parse_mechanisms(sections.get("机制", []))
    if not MECHANISM_MIN <= len(mechanisms) <= MECHANISM_MAX:
        issues.append(
            f"机制 has {len(mechanisms)} cards (expected {MECHANISM_MIN}-{MECHANISM_MAX}); "
            "merge or drop the least important instead of adding more"
        )
    for card in mechanisms:
        if PLACEHOLDER in card["name"]:
            issues.append(f"mechanism card still a placeholder: {card['name']}")
        fields = keyed(card["lines"])
        for key in MECHANISM_KEYS:
            if not fields.get(key):
                issues.append(f"mechanism '{card['name']}' is missing '{key}'")
        for key, value in fields.items():
            if key != "公式" and visible_len(value) > MECHANISM_LINE_MAX:
                issues.append(
                    f"mechanism '{card['name']}' field '{key}' is {visible_len(value)} chars (max {MECHANISM_LINE_MAX})"
                )

    evidence = bullets(sections.get("证据", []))
    if not EVIDENCE_MIN <= len(evidence) <= EVIDENCE_MAX:
        issues.append(f"证据 has {len(evidence)} entries (expected {EVIDENCE_MIN}-{EVIDENCE_MAX}); keep the claims that carry the paper")
    for entry in evidence:
        if visible_len(entry) > EVIDENCE_LINE_MAX:
            issues.append(f"证据 entry is {visible_len(entry)} chars (max {EVIDENCE_LINE_MAX}): {entry[:40]}...")

    limits = bullets(sections.get("局限", []))
    if not limits:
        issues.append("局限 is empty")
    elif len(limits) > LIMIT_MAX:
        issues.append(f"局限 has {len(limits)} entries (max {LIMIT_MAX})")

    sticking = bullets(sections.get("理解卡点", []))
    if not sticking:
        warnings.append("no 理解卡点 logged; fine if the user never got stuck, otherwise the report loses its most useful section")

    open_items = []
    for line in sections.get("待核对", []):
        match = CHECKBOX_RE.match(line)
        if match and match.group("mark").lower() != "x":
            open_items.append(match.group("label"))
    for label in open_items:
        issues.append(f"unresolved verification item: {label}")

    markers = len(MARKER_RE.findall(text))
    if markers == 0:
        warnings.append("no [[FIG:n|...]] / [[TAB:n|...]] markers on the card; the report will have no figure anchors")

    body = "\n".join(line for name, lines in sections.items() for line in lines if line.strip())
    body_chars = len(body)
    if body_chars > CARD_MAX_CHARS:
        issues.append(f"card body is {body_chars} chars (max {CARD_MAX_CHARS}); it has turned back into lecture notes")
    elif body_chars > CARD_WARN_CHARS:
        warnings.append(f"card body is {body_chars} chars; consider trimming toward {CARD_WARN_CHARS}")

    return {
        "passed": not issues,
        "issues": issues,
        "warnings": warnings,
        "stats": {
            "stages_total": len(progress),
            "stages_done": sum(1 for match in progress if match.group("mark").lower() == "x"),
            "mechanisms": len(mechanisms),
            "evidence": len(evidence),
            "limits": len(limits),
            "sticking_points": len(sticking),
            "figure_markers": markers,
            "open_items": len(open_items),
            "card_chars": body_chars,
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the paper-tutor-report paper card before writing the report.")
    parser.add_argument("--card", required=True, help="Path to paper-card.md")
    parser.add_argument("--json", action="store_true", help="Print JSON payload")
    parser.add_argument("--require-pass", action="store_true", help="Exit 2 if the gate fails")
    args = parser.parse_args(argv)

    payload = check_card(Path(args.card).expanduser())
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
