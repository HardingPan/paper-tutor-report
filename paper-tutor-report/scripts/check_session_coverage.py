#!/usr/bin/env python3
"""Gate before writing the report: check whether session notes carry enough material."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Sequence

CHECKBOX_RE = re.compile(r"^\s*-\s*\[(?P<mark>[ xX])\]\s*(?P<label>.+?)\s*$")
BULLET_RE = re.compile(r"^\s*-\s+(?P<body>.+?)\s*$")
STAGE_RE = re.compile(r"^###\s+(?P<label>S\d+\b.*)$")
BLOCK_RE = re.compile(r"^####\s+(?P<label>.+?)\s*$")
FIGURE_MARKER_RE = re.compile(r"\[\[(?:FIG|TAB):\d+\|")
SKIP_MARKER_RE = re.compile(r"跳过|skip", re.IGNORECASE)
EXAMPLE_STAGE_RE = re.compile(r"^S0\s*示例")
EMPTY_BULLET_RE = re.compile(r"^\s*-\s*(无|没有|N/?A|none)\s*[。.]?\s*$", re.IGNORECASE)
REQUIRED_BLOCK = "讲解要点"
EQUATION_BLOCK = "公式卡片"
OPEN_BLOCK = "待核对"


def split_top_sections(lines: list[str]) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {}
    current = ""
    for line in lines:
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
            continue
        if current:
            sections[current].append(line)
    return sections


def parse_checkboxes(lines: list[str]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for line in lines:
        match = CHECKBOX_RE.match(line)
        if not match:
            continue
        label = match.group("label")
        items.append(
            {
                "label": label,
                "checked": match.group("mark").lower() == "x",
                "skipped": bool(SKIP_MARKER_RE.search(label)),
            }
        )
    return items


def parse_stages(lines: list[str]) -> list[dict[str, Any]]:
    stages: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    block = ""
    for line in lines:
        stage_match = STAGE_RE.match(line)
        if stage_match:
            current = {"label": stage_match.group("label").strip(), "blocks": {}}
            stages.append(current)
            block = ""
            continue
        if current is None:
            continue
        block_match = BLOCK_RE.match(line)
        if block_match:
            block = block_match.group("label")
            current["blocks"].setdefault(block, [])
            continue
        if block and BULLET_RE.match(line) and not EMPTY_BULLET_RE.match(line):
            current["blocks"][block].append(line.strip())
    return stages


def check_notes(notes_path: Path) -> dict[str, Any]:
    if not notes_path.exists():
        return {"passed": False, "issues": [f"session notes not found: {notes_path}"], "warnings": [], "stats": {}}

    lines = notes_path.read_text(encoding="utf-8").splitlines()
    sections = split_top_sections(lines)
    issues: list[str] = []
    warnings: list[str] = []

    plan_items = parse_checkboxes(sections.get("Reading Plan", []))
    coverage_items = parse_checkboxes(sections.get("Contract Coverage", []))
    stages = parse_stages(sections.get("Stage Notes", []))

    if not plan_items:
        issues.append("Reading Plan is empty; write the staged plan and confirm it with the user first")
    if not coverage_items:
        issues.append("Contract Coverage checklist is missing; re-scaffold the notes")

    placeholder_plan = [item["label"] for item in plan_items if "待填写" in item["label"]]
    if placeholder_plan:
        issues.append(f"Reading Plan still holds placeholders: {placeholder_plan}")

    uncovered = [item["label"] for item in coverage_items if not item["checked"]]
    skipped = [item["label"] for item in coverage_items if item["checked"] and item["skipped"]]
    for label in uncovered:
        issues.append(f"contract section not covered yet: {label}")

    pending_plan = [item["label"] for item in plan_items if not item["checked"] and "待填写" not in item["label"]]
    for label in pending_plan:
        warnings.append(f"reading plan stage not finished: {label}")

    real_stages = [stage for stage in stages if not EXAMPLE_STAGE_RE.match(stage["label"])]
    if any(EXAMPLE_STAGE_RE.match(stage["label"]) for stage in stages):
        issues.append("the scaffold example stage (S0 示例) is still present; delete it")
    if not real_stages:
        issues.append("no stage notes recorded; append notes after each stage instead of writing them at the end")

    equation_cards = 0
    open_items: list[str] = []
    for stage in real_stages:
        blocks = stage["blocks"]
        if not blocks.get(REQUIRED_BLOCK):
            issues.append(f"stage has no '{REQUIRED_BLOCK}' content: {stage['label']}")
        equation_cards += len(blocks.get(EQUATION_BLOCK, []))
        for entry in blocks.get(OPEN_BLOCK, []):
            match = CHECKBOX_RE.match(entry)
            if match and match.group("mark").lower() != "x":
                open_items.append(f"{stage['label']} :: {match.group('label')}")

    for item in open_items:
        issues.append(f"unresolved verification item: {item}")

    body = "\n".join(lines)
    figure_cues = len(FIGURE_MARKER_RE.findall(body))
    if equation_cards == 0:
        warnings.append("no equation cards recorded; confirm the paper really has no key formulas")
    if figure_cues == 0:
        warnings.append("no figure/table cues recorded; the report will have no [[FIG:n|...]] markers to place")

    question_blocks = sum(1 for stage in real_stages if stage["blocks"].get("用户提问与澄清"))
    if real_stages and question_blocks == 0:
        warnings.append("no user questions logged; the report will lose the most valuable walkthrough material")

    return {
        "passed": not issues,
        "issues": issues,
        "warnings": warnings,
        "stats": {
            "plan_total": len(plan_items),
            "plan_done": sum(1 for item in plan_items if item["checked"]),
            "coverage_total": len(coverage_items),
            "coverage_done": sum(1 for item in coverage_items if item["checked"]),
            "coverage_skipped": skipped,
            "stage_count": len(real_stages),
            "equation_cards": equation_cards,
            "figure_cues": figure_cues,
            "open_items": len(open_items),
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check paper-tutor-report session notes coverage before writing.")
    parser.add_argument("--notes", required=True, help="Path to session-notes.md")
    parser.add_argument("--json", action="store_true", help="Print JSON payload")
    parser.add_argument("--require-pass", action="store_true", help="Exit 2 if the gate fails")
    args = parser.parse_args(argv)

    payload = check_notes(Path(args.notes).expanduser())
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
