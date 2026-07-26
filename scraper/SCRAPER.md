# NightOwlScraper — Scraper Package Documentation

> A headless Chromium scraping engine built on **Playwright** that navigates web pages and exports them in multiple formats.

---

## Table of Contents

1. [Overview](#overview)
2. [Architecture](#architecture)
3. [Package Structure](#package-structure)
4. [Core Concepts](#core-concepts)
   - [ScrapeRequest & ScrapeOptions](#scraperequest--scrapeoptions)
   - [ScrapeResult & ExportedFile](#scraperesult--exportedfile)
5. [ScraperEngine](#scraperengine)
   - [Lifecycle](#lifecycle)
   - [scrape()](#scrape)
   - [Browser Launch Flags](#browser-launch-flags)
6. [Exporters](#exporters)
   - [Image Exporter](#image-exporter)
   - [PDF Exporter](#pdf-exporter)
   - [MHTML Exporter](#mhtml-exporter)
   - [Markdown Exporter](#markdown-exporter)
7. [Utilities](#utilities)
8. [CLI Test Runner](#cli-test-runner)
9. [Data Flow Diagram](#data-flow-diagram)
10. [Output Structure](#output-structure)

---

## Overview

The `scraper` package is the engine at the heart of NightOwlScraper. Given a URL, it:

1. Launches a **headless Chromium** browser via [Playwright](https://playwright.dev/python/).
2. Navigates to the page and waits for it to fully load (including JavaScript execution).
3. Extracts **page metadata** (title, description, language, link count, image count).
4. Exports the page to one or more of four formats: **Image**, **PDF**, **MHTML**, **Markdown**.
5. Returns a structured `ScrapeResult` containing all metadata and paths to the generated files.

---

## Architecture

```
scraper/
├── __init__.py            ← Public API surface
├── engine.py              ← Browser lifecycle + scrape orchestration
├── models.py              ← Pydantic data models (request / result)
├── utils.py               ← Shared helpers (URL validation, filenames, paths)
├── run-scraper-test.py    ← Standalone CLI test runner
└── exporters/
    ├── image.py           ← PNG / JPEG screenshot
    ├── pdf.py             ← PDF via Playwright page.pdf()
    ├── mhtml.py           ← MHTML archive via Chrome DevTools Protocol
    └── markdown.py        ← HTML → clean Markdown conversion
```

---

## Package Structure

### `scraper/__init__.py`

Re-exports the entire public API so consumers only need one import:

```python
from scraper import ScraperEngine, ScrapeRequest, ScrapeOptions, ExportFormat
```

Exports: `ScraperEngine`, `ScrapeRequest`, `ScrapeOptions`, `ScrapeResult`,
`ExportFormat`, `ExportedFile`, `ImageFormat`, `PageMeta`, `PageSize`.

---

## Core Concepts

### ScrapeRequest & ScrapeOptions

Defined in [`scraper/models.py`](scraper/models.py).

**`ScrapeRequest`** is the top-level input to the engine:

| Field     | Type           | Description                          |
|-----------|----------------|--------------------------------------|
| `url`     | `str`          | The target URL to scrape             |
| `options` | `ScrapeOptions`| All behavioural and export settings  |

**`ScrapeOptions`** controls every aspect of how the page is loaded and saved:

| Field                | Type              | Default        | Description |
|----------------------|-------------------|----------------|-------------|
| `user_agent`         | `str \| None`     | `None`         | Override Playwright's default UA. When `None`, a standard Windows Chrome UA is used to avoid bot blocking. |
| `viewport_width`     | `int`             | `1280`         | Browser viewport width in pixels |
| `viewport_height`    | `int`             | `800`          | Browser viewport height in pixels |
| `javascript_enabled` | `bool`            | `True`         | Enable or disable JavaScript execution |
| `wait_until`         | `str`             | `"networkidle"`| Playwright navigation wait strategy: `"load"`, `"domcontentloaded"`, or `"networkidle"` |
| `extra_wait_ms`      | `int`             | `0`            | Additional milliseconds to sleep after the page load event fires |
| `timeout_ms`         | `int`             | `30000`        | Navigation timeout in milliseconds |
| `headless`           | `bool`            | `True`         | `True` for headless mode; `False` opens a visible Chromium browser window |
| `interactive`        | `bool`            | `False`        | `True` pauses execution and displays a floating capture trigger button in the browser & UI |
| `formats`            | `list[ExportFormat]` | `["image"]` | Which export formats to produce |
| `full_page`          | `bool`            | `True`         | Capture the entire scrollable page (not just viewport) for screenshots |
| `image_format`       | `ImageFormat`     | `"png"`        | `"png"` (lossless) or `"jpeg"` (compressed) |
| `page_size`          | `PageSize`        | `"A4"`         | Paper size for PDF: `"A4"`, `"Letter"`, `"A3"` |
| `pdf_print_background` | `bool`          | `True`         | Include CSS background colours and images in the PDF |

---

### ScrapeResult & ExportedFile

**`ScrapeResult`** is returned by `engine.scrape()`:

| Field        | Type                  | Description |
|--------------|-----------------------|-------------|
| `url`        | `str`                 | The scraped URL |
| `job_id`     | `str`                 | Unique identifier for the job |
| `success`    | `bool`                | `True` if scraping completed without fatal errors |
| `error`      | `str \| None`         | Error message if `success` is `False` |
| `meta`       | `PageMeta \| None`    | Page metadata (title, description, etc.) |
| `exports`    | `list[ExportedFile]`  | Metadata for every successfully generated file |
| `created_at` | `float \| None`       | Execution epoch timestamp in seconds |

**`PageMeta`** contains data extracted via JavaScript:

| Field          | Description                           |
|----------------|---------------------------------------|
| `title`        | `document.title`                      |
| `description`  | `<meta name="description">` content   |
| `canonical_url`| `<link rel="canonical">` href         |
| `language`     | `<html lang="...">` attribute         |
| `num_links`    | Count of `<a href>` elements          |
| `num_images`   | Count of `<img>` elements             |

**`ExportedFile`** describes a single output file:

| Field        | Description                      |
|--------------|----------------------------------|
| `format`     | `ExportFormat` enum value        |
| `path`       | Absolute `Path` to the file      |
| `size_bytes` | File size in bytes               |
| `url`        | `str \| None` — Web download link served via static mount (e.g. `/static/job_id/filename`) |

---

## ScraperEngine

Defined in [`scraper/engine.py`](scraper/engine.py). The central class that manages the Playwright browser and orchestrates all scraping.

### Lifecycle

`ScraperEngine` is designed to be used as an **async context manager**:

```python
async with ScraperEngine(headless=True, timeout=30_000) as engine:
    result = await engine.scrape(request, job_id="my-job", output_base=Path("output"))
```

Alternatively, manage the lifecycle manually:

```python
engine = ScraperEngine()
await engine.start()   # Launches Playwright + Chromium
result = await engine.scrape(...)
await engine.stop()    # Closes browser + Playwright
```

| Method    | Description |
|-----------|-------------|
| `start()` | Initialises Playwright and launches the Chromium browser process. Is a no-op if already started. |
| `stop()`  | Closes the browser and stops the Playwright instance. Called automatically on context exit. |

### scrape()

```python
result = await engine.scrape(request, job_id, output_base)
```

**Execution steps:**

1. **Validation** — Checks that the URL is well-formed using `is_valid_url()`.
2. **Context creation** — Opens an isolated `BrowserContext` with the configured viewport, User-Agent, and JavaScript settings.
3. **Navigation** — Calls `page.goto(url, wait_until=...)` and optionally sleeps for `extra_wait_ms`.
4. **Metadata extraction** — Runs a JavaScript snippet on the live DOM to pull `title`, `description`, `canonical`, `lang`, link count, and image count into a `PageMeta` object.
5. **Export loop** — For each format in `options.formats`, delegates to the appropriate exporter (see [Exporters](#exporters)).
6. **Cleanup** — Closes the page context in a `finally` block regardless of success or failure.
7. **Returns** `ScrapeResult`.

### Browser Launch Flags

When starting Chromium, the following flags are always applied:

| Flag | Purpose |
|------|---------|
| `--no-sandbox` | Disables the OS-level sandbox. Required in Docker/root environments where user namespaces are unavailable. |
| `--disable-dev-shm-usage` | Forces Chromium to use `/tmp` instead of `/dev/shm`. Prevents crashes in containers where shared memory is limited (typically 64 MB by default). |
| `--disable-gpu` | Disables GPU hardware acceleration. Unnecessary in headless/server environments and avoids driver-related warnings. |

---

## Exporters

Each exporter is an `async` function that receives the already-navigated Playwright `Page` object and writes a file to disk, returning the file size in bytes.

### Image Exporter

**File:** [`scraper/exporters/image.py`](scraper/exporters/image.py)

Captures a screenshot using Playwright's built-in `page.screenshot()`.

```python
size = await export_image(page, path, full_page=True, fmt="png")
```

| Parameter      | Description |
|----------------|-------------|
| `full_page`    | `True` scrolls the entire page before capturing; `False` captures only the visible viewport. |
| `fmt`          | `"png"` for lossless, `"jpeg"` for lossy compressed output. |
| `jpeg_quality` | JPEG compression quality (0–100). Only applied when `fmt="jpeg"`. Default: `90`. |

---

### PDF Exporter

**File:** [`scraper/exporters/pdf.py`](scraper/exporters/pdf.py)

Renders the page as a printer-ready PDF using Playwright's `page.pdf()`.

```python
size = await export_pdf(page, path, page_size="A4", print_background=True)
```

| Parameter           | Description |
|---------------------|-------------|
| `page_size`         | Paper format: `"A4"`, `"A3"`, `"Letter"`, `"Legal"`, `"Tabloid"`. |
| `print_background`  | Whether to include CSS backgrounds and images in the PDF. |
| `margin_px`         | Uniform page margin (top/right/bottom/left) in pixels. Default: `40px`. |

> **Note:** PDF generation uses Chromium-only internals. It will raise an error if called against a Firefox or WebKit context.

---

### MHTML Exporter

**File:** [`scraper/exporters/mhtml.py`](scraper/exporters/mhtml.py)

Captures a complete **MIME HTML (MHTML) archive** — a single file containing the full HTML document plus all embedded resources (images, CSS, fonts) — using the low-level **Chrome DevTools Protocol (CDP)**.

```python
size = await export_mhtml(page, path)
```

**How it works:**
1. Opens a CDP session on the current page (`page.context.new_cdp_session(page)`).
2. Sends the `Page.captureSnapshot` command with `format: "mhtml"`.
3. Writes the returned MHTML string to disk in **binary mode** (`write_bytes`) to preserve the `\r\n` CRLF line endings that MHTML requires — writing in text mode on Windows would corrupt the MIME structure by doubling the carriage return.
4. Detaches the CDP session in a `finally` block.

> **Note:** MHTML export requires a Chromium context; Firefox and WebKit do not expose the CDP `Page.captureSnapshot` command.

---

### Markdown Exporter

**File:** [`scraper/exporters/markdown.py`](scraper/exporters/markdown.py)

Converts the full rendered page HTML into clean, readable **Markdown**.

```python
size = await export_markdown(page, path, url="https://example.com")
```

**Processing pipeline:**

1. **Fetch HTML** — `page.content()` retrieves the fully-rendered post-JavaScript DOM.
2. **Clean HTML** (via `_clean_html()`):
   - Strips noisy tags: `<script>`, `<style>`, `<nav>`, `<footer>`, `<aside>`, `<header>`, `<form>`, `<button>`, `<svg>`, `<canvas>`, `<iframe>`, `<noscript>`.
   - Removes HTML comments.
   - Removes elements hidden via `display: none`.
3. **Extract metadata** — Reads `<title>`, `<meta name="description">`, and the URL, plus the current UTC timestamp.
4. **YAML front-matter** — Prepends a structured front-matter block to the output:
   ```yaml
   ---
   title: "Example Domain"
   description: "..."
   url: "https://example.com"
   scraped_at: "2026-07-21T08:00:00+00:00"
   ---
   ```
5. **Convert to Markdown** — Uses [`markdownify`](https://github.com/matthewwithanm/python-markdownify) targeting the `<main>`, `<article>`, or `<body>` element with ATX-style headings (`# H1`) and `-` list bullets.
6. **Post-process Markdown** — Collapses excess blank lines and trims trailing whitespace.
7. **Write to disk** in UTF-8.

**Stripped HTML tags (boilerplate removal):**

| Tag | Reason |
|-----|--------|
| `<script>`, `<style>`, `<noscript>` | Code and styling, not content |
| `<nav>`, `<header>`, `<footer>`, `<aside>` | Site chrome, not article content |
| `<form>`, `<button>` | Interactive UI elements |
| `<svg>`, `<canvas>`, `<iframe>` | Non-textual media |

---

## Utilities

**File:** [`scraper/utils.py`](scraper/utils.py)

| Function | Description |
|----------|-------------|
| `sanitize_filename(name, max_length, replacement)` | Converts any string into a safe filename. Normalises Unicode → ASCII, strips illegal characters, collapses repeated separators, and truncates at `max_length`. |
| `url_to_filename(url)` | Derives a short human-readable filename stem from a URL. Strips `www.`, combines host and path with `_`, then sanitizes. Max 48 characters. Example: `https://example.com/about` → `example.com_about`. |
| `ensure_output_dir(base_output, job_id)` | Creates and returns `base_output / job_id`. Raises `RuntimeError` if the path exists but is not a directory. |
| `file_size(path)` | Returns the size of a file in bytes, or `0` if it doesn't exist. Used by all exporters. |
| `is_valid_url(url)` | Returns `True` if the URL starts with `http://` or `https://` and matches a permissive URL pattern. Used by `ScraperEngine.scrape()` to reject invalid inputs early. |

---

## CLI Test Runner

**File:** [`scraper/run-scraper-test.py`](scraper/run-scraper-test.py)

A standalone command-line script for testing the scraper core directly from a terminal, without starting the FastAPI server.

**Usage (from the project root):**

```bash
python scraper/run-scraper-test.py <url> [options]
```

**Options:**

| Flag | Default | Description |
|------|---------|-------------|
| `--formats` | `["image"]` | One or more formats: `image`, `pdf`, `mhtml`, `md` |
| `--output` | `./output` | Base output directory |
| `--full-page` | `True` | Capture the full scrollable page height |
| `--job-id` | *auto-generated* | Custom job ID (subfolder name). Auto-generated from URL slug + random hex if omitted. |

**Example:**

```bash
# Capture screenshot and Markdown from a CSIS article
python scraper/run-scraper-test.py https://www.csis.org/programs/example --formats image md

# All four formats, full page
python scraper/run-scraper-test.py https://example.com --formats image pdf mhtml md --full-page
```

**Console output:**

```
[NightOwlScraper]
   URL     : https://example.com
   Formats : ['image', 'md']
   Job ID  : example.com-cf80e0
   Output  : output\example.com-cf80e0

[DONE]
   Title   : Example Domain
   Links   : 1  Images: 0

   [IMAGE]  example.com.png  (10.6 KB) (output\example.com-cf80e0\example.com.png)
   [MD   ]  example.com.md   (0.3 KB) (output\example.com-cf80e0\example.com.md)
```

---

## Data Flow Diagram

```
User / CLI / FastAPI
        │
        │  ScrapeRequest(url, ScrapeOptions)
        ▼
  ScraperEngine.scrape()
        │
        ├─► is_valid_url(url)           → Reject early if malformed
        │
        ├─► _new_context(options)       → BrowserContext (UA, viewport, JS)
        │
        ├─► _navigate(page, url)        → page.goto() + optional sleep
        │
        ├─► _extract_meta(page, url)    → JavaScript eval → PageMeta
        │
        └─► for fmt in formats:
                │
                ├─► IMAGE  → export_image()    → .png / .jpeg
                ├─► PDF    → export_pdf()      → .pdf
                ├─► MHTML  → export_mhtml()    → .mhtml (via CDP)
                └─► MD     → export_markdown() → .md
                                │
                                ▼
                         ExportedFile(format, path, size_bytes)
                                │
                                ▼
                      ScrapeResult(url, job_id, success, meta, exports)
```

---

## Output Structure

Every scrape job creates a dedicated subfolder inside the configured `output/` directory:

```
output/
└── example.com-cf80e0/          ← job_id (url-slug + random hex)
    ├── example.com.png           ← screenshot (image exporter)
    ├── example.com.pdf           ← PDF document
    ├── example.com.mhtml         ← full web archive
    ├── example.com.md            ← cleaned Markdown with YAML front-matter
    └── result.json               ← (added by FastAPI backend) structured job metadata
```

The `result.json` file is written by the FastAPI backend (`backend/main.py`) after a scrape completes and is used to persist job history across server restarts.
