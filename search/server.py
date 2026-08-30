#!/usr/bin/env python3
"""Local read-only API for the PDF question-bank search interface."""

from __future__ import annotations

import argparse
import difflib
import json
import mimetypes
import re
import sqlite3
import unicodedata
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

APP_DIR = Path(__file__).resolve().parent
ROOT_DIR = APP_DIR.parent
DB_PATH = APP_DIR / "data" / "index.sqlite3"


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return "".join(ch for ch in text if ch.isalnum())


def bigrams(text: str) -> set[str]:
    if len(text) < 2:
        return {text} if text else set()
    return {text[index : index + 2] for index in range(len(text) - 1)}


def fuzzy_score(query: str, text: str) -> float:
    grams = bigrams(query)
    if not grams or not text:
        return 0.0
    overlap = sum(1 for gram in grams if gram in text) / len(grams)
    threshold = 0.66 if len(query) <= 4 else 0.46
    unique_chars = set(query)
    char_overlap = sum(1 for char in unique_chars if char in text) / len(unique_chars)
    if overlap < threshold and char_overlap < 0.60:
        return 0.0
    anchors: list[int] = []
    for gram in grams:
        start = 0
        while len(anchors) < 36:
            position = text.find(gram, start)
            if position < 0:
                break
            anchors.append(position)
            start = position + 1
        if len(anchors) >= 36:
            break
    if not anchors:
        for char in unique_chars:
            position = text.find(char)
            if position >= 0:
                anchors.append(position)
        if not anchors:
            return 0.0
    radius = max(2, round(len(query) * 0.18))
    best = 0.0
    for position in anchors:
        left = max(0, position - radius)
        for length in range(max(2, len(query) - radius), len(query) + radius + 1):
            candidate = text[left : left + length]
            if candidate:
                best = max(best, difflib.SequenceMatcher(None, query, candidate, autojunk=False).ratio())
    return max(best, overlap * 0.78, char_overlap * 0.70)


def make_snippet(text: str, raw_query: str, normalized_query: str, limit: int = 380) -> str:
    clean_text = re.sub(r"[ \t]+", " ", text).strip()
    if not clean_text:
        return "该页未识别到可搜索文字，请查看原页。"
    raw_position = clean_text.casefold().find(raw_query.casefold())
    if raw_position >= 0:
        start = max(0, raw_position - 95)
        end = min(len(clean_text), raw_position + len(raw_query) + 220)
        prefix = "…" if start else ""
        suffix = "…" if end < len(clean_text) else ""
        return prefix + clean_text[start:end].strip() + suffix

    query_grams = bigrams(normalized_query)
    lines = [line.strip() for line in clean_text.splitlines() if line.strip()]
    if lines:
        scored = []
        for index, line in enumerate(lines):
            compact = normalize(line)
            score = sum(1 for gram in query_grams if gram in compact)
            scored.append((score, index))
        _, best_index = max(scored)
        chosen = "\n".join(lines[max(0, best_index - 1) : best_index + 3])
        if len(chosen) > limit:
            chosen = chosen[:limit].rstrip() + "…"
        return chosen
    return clean_text[:limit].rstrip() + ("…" if len(clean_text) > limit else "")


def db() -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    return connection


class Handler(BaseHTTPRequestHandler):
    server_version = "QuestionBank/1.0"

    def log_message(self, fmt: str, *args) -> None:
        if self.path != "/api/health":
            super().log_message(fmt, *args)

    def cors(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Range")

    def json_response(self, payload: dict, status: int = 200) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.cors()
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self.cors()
        self.end_headers()

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/health":
                return self.json_response({"ok": DB_PATH.exists()})
            if not DB_PATH.exists():
                return self.json_response({"error": "索引尚未建立"}, 503)
            if parsed.path == "/api/meta":
                return self.handle_meta()
            if parsed.path == "/api/search":
                return self.handle_search(parse_qs(parsed.query))
            match = re.fullmatch(r"/thumb/(\d+)", parsed.path)
            if match:
                return self.handle_thumbnail(int(match.group(1)))
            match = re.fullmatch(r"/pdf/(\d+)", parsed.path)
            if match:
                return self.handle_pdf(int(match.group(1)))
            self.json_response({"error": "Not found"}, 404)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as exc:
            self.json_response({"error": str(exc)}, 500)

    def handle_meta(self) -> None:
        with db() as connection:
            counts = connection.execute("SELECT COUNT(*) files, COALESCE(SUM(page_count),0) pages FROM files").fetchone()
            projects = [dict(row) for row in connection.execute("SELECT project name, SUM(page_count) count FROM files GROUP BY project ORDER BY project")]
            sets = [dict(row) for row in connection.execute("SELECT project,set_name, SUM(page_count) count FROM files GROUP BY project,set_name ORDER BY project,set_name")]
            indexed = connection.execute("SELECT value FROM metadata WHERE key='indexed_at'").fetchone()
        self.json_response({"files": counts["files"], "pages": counts["pages"], "indexed_at": indexed["value"] if indexed else None, "projects": projects, "sets": sets})

    def handle_search(self, params: dict[str, list[str]]) -> None:
        raw_query = (params.get("q") or [""])[0].strip()[:200]
        compact_query = normalize(raw_query)
        if not compact_query:
            return self.json_response({"total": 0, "results": []})
        project = (params.get("project") or [""])[0]
        set_name = (params.get("set") or [""])[0]
        try:
            limit = max(1, min(100, int((params.get("limit") or ["60"])[0])))
        except ValueError:
            limit = 60

        clauses, values = [], []
        if project:
            clauses.append("f.project=?"); values.append(project)
        if set_name:
            clauses.append("f.set_name=?"); values.append(set_name)
        where = "WHERE " + " AND ".join(clauses) if clauses else ""
        sql = f"""SELECT p.*,f.source_name,f.source_path,f.project,f.set_name
                  FROM pages p JOIN files f ON f.id=p.file_id {where}"""
        with db() as connection:
            rows = connection.execute(sql, values).fetchall()

        ranked = []
        for row in rows:
            searchable = row["normalized_text"]
            position = searchable.find(compact_query)
            if position >= 0:
                match_type, score = "exact", 2.0 - min(position, 5000) / 100000
            else:
                approximate = fuzzy_score(compact_query, searchable)
                if approximate < (0.62 if len(compact_query) <= 4 else 0.54):
                    continue
                match_type, score = "fuzzy", approximate
            item = dict(row)
            item.update({"score": round(score, 4), "match_type": match_type})
            ranked.append(item)
        ranked.sort(key=lambda item: (-item["score"], item["project"], item["set_name"], item["page_number"]))

        results = []
        for item in ranked[:limit]:
            results.append({
                "id": item["id"], "file_id": item["file_id"], "project": item["project"], "set_name": item["set_name"],
                "source_name": item["source_name"], "page_number": item["page_number"],
                "snippet": make_snippet(item["text"], raw_query, compact_query), "text": item["text"],
                "thumbnail_url": f"/thumb/{item['id']}", "pdf_url": f"/pdf/{item['file_id']}#page={item['page_number']}",
                "score": item["score"], "match_type": item["match_type"], "low_confidence": bool(item["low_confidence"]),
                "ocr_confidence": item["ocr_confidence"],
            })
        self.json_response({"query": raw_query, "total": len(ranked), "results": results})

    def handle_thumbnail(self, page_id: int) -> None:
        with db() as connection:
            row = connection.execute("SELECT thumbnail_path FROM pages WHERE id=?", (page_id,)).fetchone()
        if not row:
            return self.json_response({"error": "Not found"}, 404)
        path = (APP_DIR / row["thumbnail_path"]).resolve()
        if APP_DIR.resolve() not in path.parents:
            return self.json_response({"error": "Invalid path"}, 403)
        self.serve_file(path, "image/jpeg", cache=True)

    def handle_pdf(self, file_id: int) -> None:
        with db() as connection:
            row = connection.execute("SELECT source_path,source_name FROM files WHERE id=?", (file_id,)).fetchone()
        if not row:
            return self.json_response({"error": "Not found"}, 404)
        path = (ROOT_DIR / row["source_path"]).resolve()
        if ROOT_DIR.resolve() not in path.parents:
            return self.json_response({"error": "Invalid path"}, 403)
        self.serve_file(path, "application/pdf", filename=row["source_name"])

    def serve_file(self, path: Path, content_type: str | None = None, filename: str | None = None, cache: bool = False) -> None:
        if not path.is_file():
            return self.json_response({"error": "File missing"}, 404)
        size = path.stat().st_size
        start, end, status = 0, size - 1, HTTPStatus.OK
        range_header = self.headers.get("Range", "")
        match = re.match(r"bytes=(\d*)-(\d*)", range_header)
        if match:
            if match.group(1): start = int(match.group(1))
            if match.group(2): end = min(int(match.group(2)), size - 1)
            if not match.group(1) and match.group(2): start = max(0, size - int(match.group(2)))
            if start > end or start >= size:
                self.send_response(416); self.send_header("Content-Range", f"bytes */{size}"); self.end_headers(); return
            status = HTTPStatus.PARTIAL_CONTENT
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", content_type or mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        if status == HTTPStatus.PARTIAL_CONTENT:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        if filename:
            self.send_header("Content-Disposition", f"inline; filename*=UTF-8''{quote(filename)}")
        self.send_header("Cache-Control", "public, max-age=86400" if cache else "no-cache")
        self.cors(); self.end_headers()
        if self.command == "HEAD": return
        with path.open("rb") as handle:
            handle.seek(start); remaining = length
            while remaining:
                chunk = handle.read(min(1024 * 1024, remaining))
                if not chunk: break
                self.wfile.write(chunk); remaining -= len(chunk)


def main() -> None:
    parser = argparse.ArgumentParser(description="启动本机题库检索 API")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not DB_PATH.exists():
        raise SystemExit("检索索引尚未建立，请先运行 build_index.py。")
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"题库检索 API：http://{args.host}:{args.port}", flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__ == "__main__":
    main()
