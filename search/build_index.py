#!/usr/bin/env python3
"""Build an incremental, page-level search index for the PDF library."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import unicodedata
from datetime import datetime
from pathlib import Path

try:
    import pypdfium2 as pdfium
    from PIL import Image
    from pypdf import PdfReader
except ImportError as exc:
    raise SystemExit(f"缺少 PDF 处理组件：{exc}\n请参考 README 安装依赖后重试。")

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
DATA_DIR = APP_DIR / "data"
THUMB_DIR = DATA_DIR / "thumbs"
BIN_DIR = APP_DIR / "bin"
DB_PATH = DATA_DIR / "index.sqlite3"
OCR_SOURCE = APP_DIR / "tools" / "vision_ocr.swift"
OCR_BIN = BIN_DIR / "vision_ocr"
INDEX_VERSION = "1"
TARGET_WIDTH = 1400


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return "".join(ch for ch in text if ch.isalnum())


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def project_and_set(path: Path) -> tuple[str, str]:
    rel = path.relative_to(ROOT_DIR)
    first = rel.parts[0] if len(rel.parts) > 1 else "其他"
    if "项目一" in first:
        project = "项目一"
    elif "项目二" in first:
        project = "项目二"
    else:
        project = first
    match = re.search(r"第\s*(\d+)\s*套", path.stem)
    set_name = f"第{int(match.group(1)):02d}套" if match else ("项目汇总" if "汇总" in path.stem else path.stem)
    return project, set_name


def init_db(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        PRAGMA journal_mode=WAL;
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS files (
            id INTEGER PRIMARY KEY,
            source_path TEXT NOT NULL UNIQUE,
            source_name TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            size INTEGER NOT NULL,
            mtime_ns INTEGER NOT NULL,
            project TEXT NOT NULL,
            set_name TEXT NOT NULL,
            page_count INTEGER NOT NULL,
            indexed_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS pages (
            id INTEGER PRIMARY KEY,
            file_id INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
            page_number INTEGER NOT NULL,
            text TEXT NOT NULL,
            normalized_text TEXT NOT NULL,
            thumbnail_path TEXT NOT NULL,
            extraction_method TEXT NOT NULL,
            ocr_confidence REAL,
            low_confidence INTEGER NOT NULL DEFAULT 0,
            UNIQUE(file_id, page_number)
        );
        CREATE INDEX IF NOT EXISTS idx_files_project_set ON files(project, set_name);
        CREATE INDEX IF NOT EXISTS idx_pages_file ON pages(file_id);
        CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """
    )


def compile_ocr() -> None:
    if OCR_BIN.exists() and OCR_BIN.stat().st_mtime_ns >= OCR_SOURCE.stat().st_mtime_ns:
        return
    BIN_DIR.mkdir(parents=True, exist_ok=True)
    print("正在准备中文 OCR 组件…", flush=True)
    subprocess.run(
        ["/usr/bin/swiftc", "-framework", "Vision", "-framework", "ImageIO", str(OCR_SOURCE), "-o", str(OCR_BIN)],
        check=True,
    )


def render_thumbnail(document: pdfium.PdfDocument, page_index: int, target: Path) -> None:
    page = document[page_index]
    width, _ = page.get_size()
    scale = TARGET_WIDTH / max(width, 1)
    bitmap = page.render(scale=scale)
    image = bitmap.to_pil()
    if image.mode != "RGB":
        background = Image.new("RGB", image.size, "white")
        if image.mode == "RGBA":
            background.paste(image, mask=image.getchannel("A"))
        else:
            background.paste(image.convert("RGB"))
        image = background
    target.parent.mkdir(parents=True, exist_ok=True)
    image.save(target, "JPEG", quality=84, optimize=True, progressive=True)
    bitmap.close()
    page.close()


def meaningful_text(text: str) -> bool:
    compact = normalize(text)
    return len(compact) >= 45


def run_ocr(paths: list[Path]) -> dict[str, dict]:
    if not paths:
        return {}
    process = subprocess.run([str(OCR_BIN), *map(str, paths)], capture_output=True, text=True, check=True)
    results: dict[str, dict] = {}
    for line in process.stdout.splitlines():
        if line.strip():
            item = json.loads(line)
            results[item["path"]] = item
    return results


def safe_remove_generated(directory: Path) -> None:
    try:
        directory.resolve().relative_to(THUMB_DIR.resolve())
    except ValueError:
        return
    if directory.is_dir():
        shutil.rmtree(directory)


def index_pdf(path: Path, digest: str) -> tuple[list[dict], int]:
    print(f"\n处理：{path.relative_to(ROOT_DIR)}", flush=True)
    thumb_subdir = THUMB_DIR / digest[:16]
    if thumb_subdir.exists():
        safe_remove_generated(thumb_subdir)
    thumb_subdir.mkdir(parents=True, exist_ok=True)

    reader = PdfReader(str(path), strict=False)
    renderer = pdfium.PdfDocument(str(path))
    count = len(renderer)
    if len(reader.pages) != count:
        print(f"  提示：文本解析页数 {len(reader.pages)}，渲染页数 {count}", flush=True)

    pending_ocr: list[Path] = []
    pages: list[dict] = []
    for index in range(count):
        thumb = thumb_subdir / f"{index + 1:04d}.jpg"
        render_thumbnail(renderer, index, thumb)
        extracted = ""
        try:
            if index < len(reader.pages):
                extracted = (reader.pages[index].extract_text() or "").strip()
        except Exception:
            extracted = ""
        method = "text" if meaningful_text(extracted) else "ocr"
        if method == "ocr":
            pending_ocr.append(thumb)
        pages.append({"page_number": index + 1, "text": extracted, "thumbnail_path": str(thumb.relative_to(APP_DIR)), "method": method})
        print(f"  渲染 {index + 1}/{count}", end="\r", flush=True)
    renderer.close()
    print(" " * 40, end="\r", flush=True)

    ocr_results: dict[str, dict] = {}
    batch_size = 24
    for start in range(0, len(pending_ocr), batch_size):
        batch = pending_ocr[start : start + batch_size]
        ocr_results.update(run_ocr(batch))
        done = min(start + len(batch), len(pending_ocr))
        print(f"  OCR {done}/{len(pending_ocr)}", end="\r", flush=True)
    if pending_ocr:
        print(" " * 40, end="\r", flush=True)

    for page in pages:
        confidence = None
        if page["method"] == "ocr":
            thumb_abs = APP_DIR / page["thumbnail_path"]
            result = ocr_results.get(str(thumb_abs), {})
            page["text"] = (result.get("text") or "").strip()
            confidence = float(result.get("confidence") or 0)
        compact = normalize(page["text"])
        page["normalized_text"] = compact
        page["ocr_confidence"] = confidence
        page["low_confidence"] = int((page["method"] == "ocr" and (confidence is None or confidence < 0.45)) or len(compact) < 16)
    print(f"  完成：{count} 页，OCR {len(pending_ocr)} 页", flush=True)
    return pages, count


def discover_pdfs() -> list[Path]:
    return sorted(path for path in ROOT_DIR.rglob("*.pdf") if APP_DIR not in path.parents and "tmp" not in path.parts)


def build(force: bool = False) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    init_db(connection)
    pdfs = discover_pdfs()
    known = {row["source_path"]: row for row in connection.execute("SELECT * FROM files")}
    current_rel = {str(path.relative_to(ROOT_DIR)) for path in pdfs}

    removed = set(known) - current_rel
    for rel in removed:
        row = known[rel]
        safe_remove_generated(THUMB_DIR / row["file_hash"][:16])
        connection.execute("DELETE FROM files WHERE id=?", (row["id"],))
        print(f"移除已不存在的文件：{rel}")
    connection.commit()

    changed: list[Path] = []
    for path in pdfs:
        rel = str(path.relative_to(ROOT_DIR))
        stat = path.stat()
        row = known.get(rel)
        if force or row is None or row["size"] != stat.st_size or row["mtime_ns"] != stat.st_mtime_ns:
            changed.append(path)

    if changed:
        compile_ocr()
    print(f"发现 {len(pdfs)} 份 PDF；需要更新 {len(changed)} 份。", flush=True)

    started = time.time()
    for number, path in enumerate(changed, 1):
        rel = str(path.relative_to(ROOT_DIR))
        stat = path.stat()
        digest = sha256(path)
        old = known.get(rel)
        if not force and old is not None and old["file_hash"] == digest:
            connection.execute("UPDATE files SET size=?, mtime_ns=? WHERE id=?", (stat.st_size, stat.st_mtime_ns, old["id"]))
            connection.commit()
            print(f"跳过内容未变的文件：{rel}")
            continue
        print(f"[{number}/{len(changed)}]", end=" ", flush=True)
        pages, page_count = index_pdf(path, digest)
        project, set_name = project_and_set(path)
        indexed_at = datetime.now().astimezone().isoformat(timespec="seconds")
        with connection:
            if old is None:
                cursor = connection.execute(
                    "INSERT INTO files(source_path,source_name,file_hash,size,mtime_ns,project,set_name,page_count,indexed_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (rel, path.name, digest, stat.st_size, stat.st_mtime_ns, project, set_name, page_count, indexed_at),
                )
                file_id = cursor.lastrowid
            else:
                file_id = old["id"]
                connection.execute("DELETE FROM pages WHERE file_id=?", (file_id,))
                connection.execute(
                    "UPDATE files SET source_name=?,file_hash=?,size=?,mtime_ns=?,project=?,set_name=?,page_count=?,indexed_at=? WHERE id=?",
                    (path.name, digest, stat.st_size, stat.st_mtime_ns, project, set_name, page_count, indexed_at, file_id),
                )
            connection.executemany(
                "INSERT INTO pages(file_id,page_number,text,normalized_text,thumbnail_path,extraction_method,ocr_confidence,low_confidence) VALUES(?,?,?,?,?,?,?,?)",
                [(file_id, p["page_number"], p["text"], p["normalized_text"], p["thumbnail_path"], p["method"], p["ocr_confidence"], p["low_confidence"]) for p in pages],
            )
        if old is not None and old["file_hash"] != digest:
            safe_remove_generated(THUMB_DIR / old["file_hash"][:16])

    finished = datetime.now().astimezone().isoformat(timespec="seconds")
    with connection:
        connection.execute("INSERT OR REPLACE INTO metadata(key,value) VALUES('index_version',?)", (INDEX_VERSION,))
        connection.execute("INSERT OR REPLACE INTO metadata(key,value) VALUES('indexed_at',?)", (finished,))
    totals = connection.execute("SELECT COUNT(*) files, COALESCE(SUM(page_count),0) pages FROM files").fetchone()
    connection.close()
    print(f"\n索引已就绪：{totals['files']} 份 PDF，{totals['pages']} 页，本次用时 {time.time() - started:.1f} 秒。", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="构建题库 PDF 检索索引")
    parser.add_argument("--force", action="store_true", help="强制重建所有 PDF")
    args = parser.parse_args()
    try:
        build(force=args.force)
    except KeyboardInterrupt:
        print("\n已取消。")
        sys.exit(130)
