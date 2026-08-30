# Offline PDF Search

A universal, local PDF OCR search tool compatible with both text-based and scanned PDFs. It indexes documents page-by-page and supports keyword searches, fuzzy matching (typo tolerance), page previews, and direct navigation to specific PDF page numbers.

## Quick Start

1. Place your PDF files in the repository root directory (at the same level as the `search/` folder).
2. Double-click `start_pdf_search.command`.
3. Upon the first launch, the tool automatically performs OCR and indexing; subsequent runs only process new or modified PDFs incrementally.
4. To update the index manually, double-click `update_pdf_index.command`.

## Requirements

- macOS (utilizes the system's native Vision framework for Chinese OCR)
- Node.js 22+
- Python 3, along with the `pypdfium2`, `Pillow`, and `pypdf` libraries
- Run `npm install` inside the `search/` directory first

## Notes on Content

The `search/data/` and `node_modules/` directories are generated or installed during execution and are not included in the source code package.