#!/usr/bin/env python3
"""Shared helpers for paper-tutor-report scripts."""
from __future__ import annotations

import json
import re
import subprocess
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

try:
    import fitz  # type: ignore[import-not-found]

    FITZ_IMPORT_ERROR: Exception | None = None
except Exception as exc:  # pragma: no cover
    fitz = None  # type: ignore[assignment]
    FITZ_IMPORT_ERROR = exc

SESSION_ROOT = ".tmp/analysis/paper-tutor-report"
REPORT_ROOT = "docs/papers"
USER_AGENT = "paper-tutor-report/0.1 (+https://github.com/HardingPan)"
DOWNLOAD_TIMEOUT = 60

ARXIV_ABS_RE = re.compile(r"arxiv\.org/abs/(?P<id>[\w.\-/]+)", re.IGNORECASE)
ARXIV_PDF_RE = re.compile(r"arxiv\.org/pdf/(?P<id>[\w.\-/]+?)(?:v\d+)?(?:\.pdf)?$", re.IGNORECASE)
ARXIV_ID_RE = re.compile(r"^\d{4}\.\d{4,5}(v\d+)?$")
LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "--",
}
# Lines that look like legal notices, venue banners or preprint stamps rather than a title.
NOTICE_HINTS = (
    "proper attribution",
    "grants permission",
    "all rights reserved",
    "copyright",
    "license",
    "preprint",
    "under review",
    "submitted to",
    "accepted at",
    "to appear in",
    "conference on",
    "workshop on",
    "proceedings of",
    "arxiv:",
    "doi:",
)
TITLE_MIN_LEN = 8
TITLE_MAX_LEN = 250


def looks_like_notice(line: str) -> bool:
    lowered = line.lower()
    return any(hint in lowered for hint in NOTICE_HINTS)


def slugify(text: str, fallback: str = "paper") -> str:
    normalized = unicodedata.normalize("NFKD", text)
    ascii_text = normalized.encode("ascii", "ignore").decode("ascii").lower()
    ascii_text = re.sub(r"[^a-z0-9]+", "-", ascii_text).strip("-")
    ascii_text = re.sub(r"-{2,}", "-", ascii_text)
    words = [word for word in ascii_text.split("-") if word]
    slug = "-".join(words[:10])
    return slug or fallback


def resolve_source(source: str) -> dict[str, Any]:
    """Classify a paper source into a local PDF path or a downloadable PDF URL."""
    raw = source.strip()
    payload: dict[str, Any] = {"raw": raw, "kind": "", "path": "", "url": "", "error": ""}

    candidate = Path(raw).expanduser()
    if candidate.exists():
        if candidate.suffix.lower() != ".pdf":
            payload["error"] = f"local file is not a pdf: {candidate}"
            return payload
        payload.update({"kind": "local_pdf", "path": str(candidate.resolve())})
        return payload

    if ARXIV_ID_RE.match(raw):
        payload.update({"kind": "remote_pdf", "url": f"https://arxiv.org/pdf/{raw}"})
        return payload

    abs_match = ARXIV_ABS_RE.search(raw)
    if abs_match:
        arxiv_id = abs_match.group("id").removesuffix(".pdf")
        payload.update({"kind": "remote_pdf", "url": f"https://arxiv.org/pdf/{arxiv_id}"})
        return payload

    if raw.lower().startswith(("http://", "https://")):
        pdf_match = ARXIV_PDF_RE.search(raw)
        if pdf_match:
            payload.update({"kind": "remote_pdf", "url": f"https://arxiv.org/pdf/{pdf_match.group('id')}"})
            return payload
        payload.update({"kind": "remote_pdf", "url": raw})
        return payload

    payload["error"] = f"unrecognized source (not an existing file, arXiv id/link, or http url): {raw}"
    return payload


def download_pdf(url: str, dest: Path) -> dict[str, Any]:
    payload: dict[str, Any] = {"url": url, "path": "", "bytes": 0, "error": ""}
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/pdf,*/*"})
    try:
        with urllib.request.urlopen(request, timeout=DOWNLOAD_TIMEOUT) as response:
            data = response.read()
    except urllib.error.HTTPError as exc:
        payload["error"] = f"HTTP {exc.code} while downloading {url}"
        return payload
    except Exception as exc:
        payload["error"] = f"{type(exc).__name__}: {exc}"
        return payload

    if not data.startswith(b"%PDF"):
        payload["error"] = f"downloaded content is not a pdf (first bytes: {data[:16]!r})"
        return payload

    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    payload.update({"path": str(dest), "bytes": len(data)})
    return payload


def sanitize_text(text: str) -> str:
    for source, target in LIGATURES.items():
        text = text.replace(source, target)
    text = "".join(char for char in text if char == "\n" or char == "\t" or unicodedata.category(char)[0] != "C")
    text = re.sub(r"[ \t]+\n", "\n", text)
    return re.sub(r"\n{4,}", "\n\n\n", text)


def title_from_layout(doc: Any) -> str:
    """Pick the title from page 1 layout: largest horizontal font near the top that is not a stamp."""
    try:
        page = doc[0]
        page_height = page.rect.height or 1.0
        blocks = page.get_text("dict").get("blocks", [])
    except Exception:
        return ""

    spans: list[dict[str, Any]] = []
    for block in blocks:
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            # Skip rotated text such as the arXiv stamp printed down the left margin.
            direction = line.get("dir") or (1.0, 0.0)
            if abs(direction[0]) < 0.99 or abs(direction[1]) > 0.01:
                continue
            for span in line.get("spans", []):
                text = span.get("text", "").strip()
                bbox = span.get("bbox") or (0, 0, 0, 0)
                if len(text) < 2 or bbox[1] > page_height * 0.6:
                    continue
                spans.append({"text": text, "size": float(span.get("size", 0.0)), "y": bbox[1], "x": bbox[0]})

    if not spans:
        return ""

    # Walk font sizes from large to small; the first block that looks like a real title wins.
    for size in sorted({round(span["size"], 1) for span in spans}, reverse=True):
        if size <= 0:
            continue
        picked = [span for span in spans if abs(round(span["size"], 1) - size) < 0.7]
        picked.sort(key=lambda span: (round(span["y"], 1), span["x"]))
        candidate = re.sub(r"\s+", " ", " ".join(span["text"] for span in picked)).strip()
        if TITLE_MIN_LEN <= len(candidate) <= TITLE_MAX_LEN and not looks_like_notice(candidate):
            return candidate
    return ""


def extract_with_fitz(pdf_path: Path) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "tool": "pymupdf",
        "used": False,
        "text": "",
        "page_count": 0,
        "metadata": {},
        "layout_title": "",
        "error": "",
    }
    if fitz is None:
        payload["error"] = f"PyMuPDF not installed: {FITZ_IMPORT_ERROR}"
        return payload

    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:
        payload["error"] = f"{type(exc).__name__}: {exc}"
        return payload

    try:
        pages: list[str] = []
        for page_number, page in enumerate(doc, start=1):
            page_text = sanitize_text(page.get_text("text")).strip()
            if page_text:
                pages.append(f"=== Page {page_number} ===\n{page_text}")
        metadata = doc.metadata or {}
        payload.update(
            {
                "used": True,
                "text": ("\n\n".join(pages).strip() + "\n") if pages else "",
                "page_count": doc.page_count,
                "layout_title": title_from_layout(doc),
                "metadata": {
                    "title": str(metadata.get("title", "")).strip(),
                    "author": str(metadata.get("author", "")).strip(),
                    "subject": str(metadata.get("subject", "")).strip(),
                },
            }
        )
        return payload
    except Exception as exc:
        payload["error"] = f"{type(exc).__name__}: {exc}"
        return payload
    finally:
        doc.close()


def extract_with_pdftotext(pdf_path: Path) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "tool": "pdftotext",
        "used": False,
        "text": "",
        "page_count": 0,
        "metadata": {},
        "layout_title": "",
        "error": "",
    }
    try:
        result = subprocess.run(
            ["pdftotext", "-layout", "-enc", "UTF-8", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        payload["error"] = "pdftotext not available"
        return payload

    if result.returncode != 0:
        payload["error"] = result.stderr.strip() or "pdftotext failed"
        return payload

    payload.update({"used": True, "text": sanitize_text(result.stdout)})
    return payload


def extract_paper_text(pdf_path: Path) -> dict[str, Any]:
    """Extract paper text, preferring PyMuPDF and falling back to pdftotext."""
    primary = extract_with_fitz(pdf_path)
    if primary["used"] and primary["text"].strip():
        return primary

    fallback = extract_with_pdftotext(pdf_path)
    if fallback["used"] and fallback["text"].strip():
        fallback["error"] = primary["error"]
        return fallback

    errors = [item for item in (primary["error"], fallback["error"]) if item]
    primary["error"] = "; ".join(errors) or "no text extracted"
    return primary


def guess_title(text: str, metadata: dict[str, Any], layout_title: str = "") -> str:
    """Resolve the paper title: page-1 layout first, then pdf metadata, then a filtered line scan."""
    if layout_title:
        return layout_title

    meta_title = str(metadata.get("title", "")).strip()
    if len(meta_title) >= TITLE_MIN_LEN and not meta_title.lower().endswith(".pdf") and not looks_like_notice(meta_title):
        return meta_title

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("=== Page"):
            continue
        if len(stripped) < TITLE_MIN_LEN or len(stripped) > 200:
            continue
        if stripped.lower().startswith(("arxiv:", "http", "doi:")) or looks_like_notice(stripped):
            continue
        if sum(char.isdigit() for char in stripped) > len(stripped) / 3:
            continue
        return stripped
    return ""


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
