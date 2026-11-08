"""Rich file preview parsers and multi-audio-track streaming helpers for TeleUpload.

Supports zero-dependency stdlib extraction (via `zipfile`, `xml.etree.ElementTree`,
`csv`, and `json`) for:
- Excel / Spreadsheets (`.xlsx`, `.csv`, `.tsv`)
- Word Documents (`.docx`)
- PowerPoint Presentations (`.pptx`)
- Text, JSON, Markdown, Logs, and Source Code (`.txt`, `.json`, `.md`, `.py`, `.js`, etc.)
- Multi-audio-track inspection (`ffprobe`) and live track remuxing (`ffmpeg`) for videos
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
from pathlib import Path
import re
import shutil
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

TEXT_EXTENSIONS = {
    ".txt", ".json", ".md", ".py", ".js", ".jsx", ".ts", ".tsx",
    ".html", ".css", ".xml", ".yaml", ".yml", ".sql", ".log",
    ".ini", ".sh", ".env", ".toml", ".cfg", ".rst",
}
SPREADSHEET_EXTENSIONS = {".xlsx", ".csv", ".tsv"}
WORD_EXTENSIONS = {".docx"}
PPT_EXTENSIONS = {".pptx"}


def _local_tag(tag: str) -> str:
    """Strip XML namespace `{...}` from an ElementTree tag name."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _col_letters_to_index(col_str: str) -> int:
    """Convert Excel column letters (e.g. 'A' -> 0, 'Z' -> 25, 'AA' -> 26) to 0-based index."""
    idx = 0
    for ch in col_str.upper():
        if "A" <= ch <= "Z":
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return max(0, idx - 1)


def parse_xlsx_preview(raw_bytes: bytes, max_rows: int = 150, max_cols: int = 30) -> dict[str, Any]:
    """Parse an `.xlsx` workbook from bytes into a list of sheets and 2D row arrays."""
    sheets_out: list[dict[str, Any]] = []
    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        namelist = set(zf.namelist())

        # 1. Load shared strings table if present
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in namelist:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root:
                if _local_tag(si.tag) == "si":
                    parts = [
                        node.text or ""
                        for node in si.iter()
                        if _local_tag(node.tag) == "t" and node.text
                    ]
                    shared_strings.append("".join(parts))

        # 2. Discover sheet names from xl/workbook.xml
        sheet_Defs: list[tuple[str, str]] = []
        if "xl/workbook.xml" in namelist:
            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            for idx, elem in enumerate(wb_root.iter(), start=1):
                if _local_tag(elem.tag) == "sheet":
                    name = elem.attrib.get("name") or f"Sheet {idx}"
                    sheet_Defs.append((name, f"xl/worksheets/sheet{len(sheet_Defs) + 1}.xml"))

        if not sheet_Defs:
            sheet_files = sorted(
                n for n in namelist if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
            )
            sheet_Defs = [(f"Sheet {i + 1}", path) for i, path in enumerate(sheet_files)]

        for sheet_name, sheet_path in sheet_Defs[:10]:
            if sheet_path not in namelist:
                continue
            ws_root = ET.fromstring(zf.read(sheet_path))
            rows_data: list[list[str]] = []
            max_col_seen = 0

            for elem in ws_root.iter():
                if _local_tag(elem.tag) != "row":
                    continue
                if len(rows_data) >= max_rows:
                    break
                row_map: dict[int, str] = {}
                next_col = 0
                for cell in elem:
                    if _local_tag(cell.tag) != "c":
                        continue
                    ref = cell.attrib.get("r", "")
                    col_letters = "".join(ch for ch in ref if ch.isalpha())
                    col_idx = _col_letters_to_index(col_letters) if col_letters else next_col
                    next_col = col_idx + 1
                    if col_idx >= max_cols:
                        continue

                    cell_type = cell.attrib.get("t", "")
                    val_str = ""
                    if cell_type == "inlineStr":
                        texts = [
                            n.text or ""
                            for n in cell.iter()
                            if _local_tag(n.tag) == "t" and n.text
                        ]
                        val_str = "".join(texts)
                    else:
                        v_node = next((c for c in cell if _local_tag(c.tag) == "v"), None)
                        raw_v = v_node.text if v_node is not None and v_node.text else ""
                        if cell_type == "s" and raw_v.isdigit():
                            s_idx = int(raw_v)
                            val_str = shared_strings[s_idx] if 0 <= s_idx < len(shared_strings) else raw_v
                        else:
                            val_str = raw_v

                    row_map[col_idx] = val_str
                    if col_idx + 1 > max_col_seen:
                        max_col_seen = col_idx + 1

                if row_map:
                    width = max(max_col_seen, max(row_map.keys()) + 1)
                    rows_data.append([row_map.get(c, "") for c in range(min(width, max_cols))])

            sheets_out.append({"name": sheet_name, "rows": rows_data})

    return {
        "preview_type": "spreadsheet",
        "sheets": sheets_out,
    }


def parse_csv_preview(raw_bytes: bytes, delimiter: str = ",", max_rows: int = 150) -> dict[str, Any]:
    """Parse a `.csv` or `.tsv` file into the spreadsheet preview structure."""
    text = raw_bytes.decode("utf-8", errors="replace")
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows: list[list[str]] = []
    for idx, row in enumerate(reader):
        if idx >= max_rows:
            break
        rows.append(row[:30])
    return {
        "preview_type": "spreadsheet",
        "sheets": [{"name": "CSV Data", "rows": rows}],
    }


def parse_docx_preview(raw_bytes: bytes) -> dict[str, Any]:
    """Extract paragraphs and tables from a `.docx` file for in-browser reading."""
    paragraphs: list[dict[str, str]] = []
    tables: list[list[list[str]]] = []

    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return {"preview_type": "word", "paragraphs": [], "tables": []}

        root = ET.fromstring(zf.read("word/document.xml"))
        body = next((el for el in root if _local_tag(el.tag) == "body"), root)

        for child in body:
            tag = _local_tag(child.tag)
            if tag == "p":
                style_val = "normal"
                for ppr in child:
                    if _local_tag(ppr.tag) == "pPr":
                        for st in ppr:
                            if _local_tag(st.tag) == "pStyle":
                                style_val = (st.attrib.get(next(iter(st.attrib), ""), "") or "normal").lower()
                texts = [
                    n.text or ""
                    for n in child.iter()
                    if _local_tag(n.tag) == "t" and n.text
                ]
                line = "".join(texts).strip()
                if line:
                    paragraphs.append({"style": style_val, "text": line})
            elif tag == "tbl":
                tbl_rows: list[list[str]] = []
                for tr in child:
                    if _local_tag(tr.tag) != "tr":
                        continue
                    row_cells: list[str] = []
                    for tc in tr:
                        if _local_tag(tc.tag) != "tc":
                            continue
                        cell_texts = [
                            n.text or ""
                            for n in tc.iter()
                            if _local_tag(n.tag) == "t" and n.text
                        ]
                        row_cells.append(" ".join("".join(cell_texts).split()))
                    if row_cells:
                        tbl_rows.append(row_cells)
                if tbl_rows:
                    tables.append(tbl_rows)

    return {
        "preview_type": "word",
        "paragraphs": paragraphs[:400],
        "tables": tables[:25],
    }


def parse_pptx_preview(raw_bytes: bytes) -> dict[str, Any]:
    """Extract slide titles and text blocks from a `.pptx` presentation."""
    slides: list[dict[str, Any]] = []

    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        slide_files = sorted(
            (n for n in zf.namelist() if re.match(r"^ppt/slides/slide\d+\.xml$", n)),
            key=lambda name: int(re.findall(r"\d+", name)[0]),
        )
        for idx, slide_path in enumerate(slide_files[:60], start=1):
            root = ET.fromstring(zf.read(slide_path))
            blocks: list[str] = []
            for sp in root.iter():
                if _local_tag(sp.tag) == "txBody":
                    para_lines: list[str] = []
                    for p in sp:
                        if _local_tag(p.tag) == "p":
                            runs = [
                                n.text or ""
                                for n in p.iter()
                                if _local_tag(n.tag) == "t" and n.text
                            ]
                            line = "".join(runs).strip()
                            if line:
                                para_lines.append(line)
                    if para_lines:
                        blocks.append("\n".join(para_lines))

            title = blocks[0].split("\n")[0] if blocks else f"Slide {idx}"
            bullets = blocks[1:] if len(blocks) > 1 else []
            slides.append(
                {
                    "slide_number": idx,
                    "title": title,
                    "blocks": bullets,
                }
            )

    return {
        "preview_type": "presentation",
        "slides": slides,
    }


def parse_text_or_json_preview(raw_bytes: bytes, filename: str, max_chars: int = 200_000) -> dict[str, Any]:
    """Decode text/code/JSON files and pretty-print JSON when valid."""
    ext = Path(filename or "").suffix.lower()
    text = raw_bytes.decode("utf-8", errors="replace")
    truncated = len(text) > max_chars
    if truncated:
        text = text[:max_chars]

    language = ext.lstrip(".") or "text"
    if ext == ".json" and not truncated:
        try:
            parsed = json.loads(text)
            text = json.dumps(parsed, indent=2, ensure_ascii=False)
        except Exception:
            pass

    return {
        "preview_type": "text",
        "language": language,
        "content": text,
        "truncated": truncated,
    }


def build_structured_file_preview(raw_bytes: bytes, filename: str, mime_type: str) -> dict[str, Any]:
    """Dispatch bytes to the appropriate structured preview parser."""
    ext = Path(filename or "").suffix.lower()
    mime_lower = (mime_type or "").lower()

    if ext == ".xlsx" or "spreadsheetml" in mime_lower:
        return parse_xlsx_preview(raw_bytes)
    if ext == ".csv" or mime_lower == "text/csv":
        return parse_csv_preview(raw_bytes, delimiter=",")
    if ext == ".tsv" or mime_lower == "text/tab-separated-values":
        return parse_csv_preview(raw_bytes, delimiter="\t")
    if ext == ".docx" or "wordprocessingml" in mime_lower:
        return parse_docx_preview(raw_bytes)
    if ext == ".pptx" or "presentationml" in mime_lower:
        return parse_pptx_preview(raw_bytes)
    return parse_text_or_json_preview(raw_bytes, filename)


async def probe_video_audio_tracks(stream_url: str) -> list[dict[str, Any]]:
    """Inspect embedded audio tracks in a video stream using `ffprobe` if available."""
    ffprobe_bin = shutil.which("ffprobe")
    if not ffprobe_bin:
        return []

    proc = await asyncio.create_subprocess_exec(
        ffprobe_bin,
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_streams",
        "-select_streams",
        "a",
        stream_url,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=12.0)
        data = json.loads(stdout.decode("utf-8", errors="replace") or "{}")
        tracks: list[dict[str, Any]] = []
        for idx, stream in enumerate(data.get("streams", []) or []):
            tags = stream.get("tags") or {}
            lang = tags.get("language") or tags.get("LANGUAGE") or "und"
            title = tags.get("title") or tags.get("TITLE") or f"Audio Track {idx + 1}"
            codec = stream.get("codec_name") or "audio"
            channels = stream.get("channels") or 2
            tracks.append(
                {
                    "track_index": idx,
                    "stream_index": stream.get("index", idx),
                    "language": lang,
                    "title": title,
                    "codec": codec,
                    "channels": channels,
                    "label": f"Track {idx + 1}: {title} ({lang.upper()}, {codec}, {channels}ch)",
                }
            )
        return tracks
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        return []
