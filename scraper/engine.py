"""
scraper/engine.py
-----------------
Playwright browser lifecycle and page control.

The ScraperEngine manages a single headless Chromium instance.
It is designed to be used as an async context manager:

    async with ScraperEngine() as engine:
        result = await engine.scrape(request, job_id, output_dir)

It can also hold a persistent browser for multiple sequential scrapes
(call ``start()`` / ``stop()`` manually).
"""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path
from typing import Any, Dict, Optional

from playwright.async_api import (
    Browser,
    BrowserContext,
    CDPSession,
    Page,
    Playwright,
    async_playwright,
)

from scraper.exporters.image    import export_image
from scraper.exporters.markdown import export_markdown
from scraper.exporters.mhtml   import export_mhtml
from scraper.exporters.pdf     import export_pdf
from scraper.models import (
    ExportFormat,
    ExportedFile,
    PageMeta,
    ScrapeRequest,
    ScrapeResult,
)
from scraper.utils import ensure_output_dir, file_size, is_valid_url, url_to_filename

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Active interactive session registry
# Each entry holds:
#   page        â€“ Playwright Page
#   event       â€“ asyncio.Event; set() to trigger capture
#   cdp         â€“ CDPSession for screencast / input injection
#   context     â€“ BrowserContext (for cleanup)
#   width/heightâ€“ viewport dimensions
#   current_url â€“ last known page URL
# ---------------------------------------------------------------------------
ACTIVE_INTERACTIVE_PAGES: Dict[str, Dict[str, Any]] = {}


def trigger_manual_capture(job_id: str) -> bool:
    """Signal the interactive session for job_id to proceed with capture."""
    session = ACTIVE_INTERACTIVE_PAGES.get(job_id)
    if session and not session["event"].is_set():
        session["event"].set()
        return True
    return False


def trigger_cancel_job(job_id: str) -> bool:
    """Signal the active session for job_id to cancel immediately without exporting."""
    session = ACTIVE_INTERACTIVE_PAGES.get(job_id)
    if session:
        session["cancelled"] = True
        cancel_event = session.get("cancel_event")
        if cancel_event:
            cancel_event.set()
        event = session.get("event")
        if event:
            event.set()
        return True
    return False


def get_active_session(job_id: str) -> Optional[Dict[str, Any]]:
    """Return the active session dict for job_id, or None if not found."""
    return ACTIVE_INTERACTIVE_PAGES.get(job_id)


class ScraperEngine:
    """
    Headless Chromium controller backed by Playwright.

    Attributes
    ----------
    headless : bool
        Run browser without a visible window (always True internally;
        live view is provided via CDP screencast over WebSocket).
    timeout  : int
        Default navigation timeout in milliseconds (default 30 000 ms).
    """

    def __init__(
        self,
        headless: bool = True,
        timeout: int = 30_000,
    ) -> None:
        self.headless  = headless   # kept for API compatibility; always True
        self.timeout   = timeout

        self._playwright: Optional[Playwright] = None
        self._browser:    Optional[Browser]    = None

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        """Launch the Playwright instance and Chromium browser."""
        if self._playwright is not None:
            return  # already running

        self._playwright = await async_playwright().start()
        self._browser    = await self._playwright.chromium.launch(
            headless=True,   # always headless; live view via CDP screencast
            args=[
                "--no-sandbox",
                "--disable-dev-shm-usage",
                "--disable-gpu",
            ],
        )
        log.info("Chromium browser launched (headless=True)")

    async def stop(self) -> None:
        """Close the browser and stop Playwright."""
        if self._browser:
            await self._browser.close()
            self._browser = None
        if self._playwright:
            await self._playwright.stop()
            self._playwright = None
        log.info("Browser stopped")

    # Async context-manager support
    async def __aenter__(self) -> "ScraperEngine":
        await self.start()
        return self

    async def __aexit__(self, *_) -> None:
        await self.stop()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _new_context(self, options) -> BrowserContext:
        """Create a browser context with the given ScrapeOptions."""
        default_ua = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/122.0.0.0 Safari/537.36"
        )
        return await self._browser.new_context(
            viewport={"width": options.viewport_width, "height": options.viewport_height},
            java_script_enabled=options.javascript_enabled,
            user_agent=options.user_agent or default_ua,
        )

    async def _navigate(self, page: Page, url: str, options) -> None:
        """Navigate *page* to *url* and wait for the requested load state."""
        await page.goto(
            url,
            wait_until=options.wait_until,
            timeout=options.timeout_ms,
        )
        if options.extra_wait_ms > 0:
            await asyncio.sleep(options.extra_wait_ms / 1000)

    async def _setup_interactive_mode(
        self,
        job_id: str,
        capture_event: asyncio.Event,
    ) -> None:
        """
        Wait for the user to trigger capture via:
          â€¢ calling trigger_manual_capture(job_id) from the API, OR
          â€¢ sending {"type":"capture"} over the browser WebSocket.
        """
        log.info("[%s] Interactive mode active — waiting for capture signal...", job_id)

        deadline = time.monotonic() + 600   # 10-minute max wait
        while time.monotonic() < deadline:
            if capture_event.is_set():
                break
            await asyncio.sleep(0.25)
        else:
            log.warning("[%s] Interactive mode timed out after 10 minutes", job_id)

    @staticmethod
    async def _extract_meta(page: Page, url: str) -> PageMeta:
        """Pull page metadata via JavaScript evaluation."""
        meta = await page.evaluate(
            """() => ({
                title:        document.title || '',
                description:  (document.querySelector('meta[name="description"]')
                                || document.querySelector('meta[property="og:description"]')
                                || {content: ''}).content || '',
                canonical:    (document.querySelector('link[rel="canonical"]')
                                || {href: ''}).href || '',
                language:     document.documentElement.lang || '',
                numLinks:     document.querySelectorAll('a[href]').length,
                numImages:    document.querySelectorAll('img').length,
            })"""
        )
        return PageMeta(
            title          = meta.get("title",       ""),
            description    = meta.get("description", ""),
            canonical_url  = meta.get("canonical",   "") or url,
            language       = meta.get("language",    ""),
            num_links      = meta.get("numLinks",    0),
            num_images     = meta.get("numImages",   0),
        )

    # ------------------------------------------------------------------
    # Public scrape API
    # ------------------------------------------------------------------

    async def scrape(
        self,
        request: ScrapeRequest,
        job_id: str,
        output_base: Path,
    ) -> ScrapeResult:
        """
        Scrape *request.url* and export to all requested formats.
        """
        if self._browser is None:
            raise RuntimeError("ScraperEngine is not started. Call start() or use 'async with'.")

        url     = request.url.strip()
        options = request.options

        if not is_valid_url(url):
            return ScrapeResult(
                url=url, job_id=job_id, success=False,
                error=f"Invalid URL: {url!r}",
                created_at=time.time(),
            )

        job_dir    = ensure_output_dir(output_base, job_id)
        stem       = url_to_filename(url)
        exports:   list[ExportedFile] = []
        page_meta: Optional[PageMeta] = None
        created_at = time.time()

        context = await self._new_context(options)
        try:
            page = await context.new_page()

            # Open CDP session & register active interactive session for live preview
            cdp_session: CDPSession = await context.new_cdp_session(page)
            capture_event = asyncio.Event()
            ACTIVE_INTERACTIVE_PAGES[job_id] = {
                "page":        page,
                "event":       capture_event,
                "cdp":         cdp_session,
                "context":     context,
                "width":       options.viewport_width,
                "height":      options.viewport_height,
                "current_url": page.url,
            }

            try:
                # Navigate
                log.info("[%s] Navigating to %s", job_id, url)
                if options.interactive:
                    # Use "commit" so the navigation resolves as soon as initial response is received.
                    try:
                        await page.goto(url, wait_until="commit", timeout=options.timeout_ms)
                    except Exception as exc:
                        log.warning("[%s] Initial navigation failed, opening interactive panel anyway: %s", job_id, exc)
                else:
                    await self._navigate(page, url, options)

                # Interactive wait (if requested)
                if options.interactive:
                    await self._setup_interactive_mode(job_id, capture_event)

                # Check if job was cancelled by user
                session_info = ACTIVE_INTERACTIVE_PAGES.get(job_id, {})
                if session_info.get("cancelled"):
                    log.info("[%s] Job cancelled by user — skipping metadata and exporters", job_id)
                    return ScrapeResult(
                        url=url, job_id=job_id, success=False,
                        error="Scrape job stopped by user",
                        created_at=created_at,
                    )

                # Capture the actual final URL of the page (after redirects / interactive user navigation)
                final_url = page.url if (page and page.url) else url

                # Extract metadata
                page_meta = await self._extract_meta(page, final_url)
                log.info("[%s] Page: %r (%s)", job_id, page_meta.title, final_url)

                # Run exporters
                for fmt in options.formats:
                    try:
                        exported = await self._run_exporter(fmt, page, job_dir, stem, options, final_url)
                        exports.append(exported)
                        log.info("[%s] Exported %s → %s", job_id, fmt, exported.path.name)
                    except Exception as exc:
                        log.error("[%s] Export %s failed: %s", job_id, fmt, exc)

            finally:
                try:
                    await cdp_session.send("Page.stopScreencast")
                except Exception:
                    pass
                ACTIVE_INTERACTIVE_PAGES.pop(job_id, None)

        except Exception as exc:
            log.exception("[%s] Scrape failed: %s", job_id, exc)
            return ScrapeResult(
                url=page.url if (page and page.url) else url, job_id=job_id, success=False,
                error=str(exc), meta=page_meta, exports=exports,
                created_at=created_at,
            )
        finally:
            await context.close()

        return ScrapeResult(
            url=final_url, job_id=job_id, success=True,
            meta=page_meta, exports=exports,
            created_at=created_at,
        )

    async def _run_exporter(
        self,
        fmt: ExportFormat,
        page: Page,
        job_dir: Path,
        stem: str,
        options,
        url: str,
    ) -> ExportedFile:
        """Dispatch to the correct exporter and return an ExportedFile."""
        if fmt == ExportFormat.IMAGE:
            ext  = options.image_format.value
            path = job_dir / f"{stem}.{ext}"
            size = await export_image(page, path, full_page=options.full_page, fmt=ext)

        elif fmt == ExportFormat.PDF:
            path = job_dir / f"{stem}.pdf"
            size = await export_pdf(
                page, path,
                page_size=options.page_size.value,
                print_background=options.pdf_print_background,
            )

        elif fmt == ExportFormat.MHTML:
            path = job_dir / f"{stem}.mhtml"
            size = await export_mhtml(page, path)

        elif fmt == ExportFormat.MD:
            path = job_dir / f"{stem}.md"
            size = await export_markdown(page, path, url=url)

        else:
            raise ValueError(f"Unknown export format: {fmt}")

        download_url = f"/static/{job_dir.name}/{path.name}"
        return ExportedFile(format=fmt, path=path, size_bytes=size, url=download_url)

