"""
tests/test_scraper_engine.py
----------------------------
Pytest and Unittest compatible test suite for the Scraper Engine.
"""

from __future__ import annotations

import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path

# Ensure project root is on sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scraper.models import ExportFormat, PageMeta, ScrapeOptions, ScrapeRequest, ScrapeResult
from scraper.utils import ensure_output_dir, file_size, is_valid_url, url_to_filename
from scraper.engine import ScraperEngine, ACTIVE_INTERACTIVE_PAGES


class TestScraperUtilsAndModels(unittest.TestCase):
    """Unit tests for Scraper utility functions and data models."""

    def test_is_valid_url(self):
        self.assertTrue(is_valid_url("https://example.com"))
        self.assertTrue(is_valid_url("http://localhost:8000"))
        self.assertTrue(is_valid_url("https://news.ycombinator.com/item?id=12345"))
        self.assertFalse(is_valid_url("not_a_url"))
        self.assertFalse(is_valid_url("ftp://example.com"))
        self.assertFalse(is_valid_url(""))

    def test_url_to_filename(self):
        self.assertEqual(url_to_filename("https://example.com"), "example.com")
        self.assertEqual(url_to_filename("https://www.example.com/about/us"), "example.com_about_us")
        self.assertEqual(url_to_filename("http://test.org?query=1"), "test.org")

    def test_scrape_options_defaults(self):
        opts = ScrapeOptions()
        self.assertIn(ExportFormat.IMAGE, opts.formats)
        self.assertTrue(opts.full_page)
        self.assertTrue(opts.javascript_enabled)
        self.assertEqual(opts.viewport_width, 1280)
        self.assertEqual(opts.viewport_height, 800)

    def test_scrape_request_model(self):
        req = ScrapeRequest(
            url="https://example.com",
            options=ScrapeOptions(
                formats=[ExportFormat.IMAGE, ExportFormat.PDF],
                full_page=False,
                viewport_width=1920,
                viewport_height=1080
            )
        )
        self.assertEqual(req.url, "https://example.com")
        self.assertEqual(len(req.options.formats), 2)
        self.assertEqual(req.options.viewport_width, 1920)


class TestScraperEngineAsync(unittest.IsolatedAsyncioTestCase):
    """Async Integration tests for the Playwright Scraper Engine."""

    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.output_base = Path(self.temp_dir.name)

    async def asyncTearDown(self):
        self.temp_dir.cleanup()

    async def test_engine_context_manager(self):
        """Verify engine starts and closes browser properly with async context manager."""
        async with ScraperEngine() as engine:
            self.assertIsNotNone(engine._browser)
            self.assertTrue(engine._browser.is_connected())
        self.assertIsNone(engine._browser)

    async def test_scrape_example_domain(self):
        """Run an end-to-end scrape test on a standard public URL."""
        request = ScrapeRequest(
            url="https://example.com",
            options=ScrapeOptions(
                formats=[ExportFormat.IMAGE, ExportFormat.MD],
                full_page=True,
                viewport_width=1280,
                viewport_height=800,
                wait_until="domcontentloaded",
                timeout_ms=15000,
            ),
        )

        job_id = "test_run_example_com"
        async with ScraperEngine() as engine:
            result: ScrapeResult = await engine.scrape(
                request=request,
                job_id=job_id,
                output_base=self.output_base
            )

        # Assertions
        self.assertTrue(result.success, f"Scrape failed with error: {result.error}")
        self.assertEqual(result.job_id, job_id)
        self.assertIsNotNone(result.meta)
        self.assertIn("Example Domain", result.meta.title)
        self.assertGreater(len(result.exports), 0)

        # Verify exported files exist on disk
        for exp in result.exports:
            self.assertTrue(exp.path.exists(), f"Export file missing: {exp.path}")
            self.assertGreater(exp.size_bytes, 0, f"Export file empty: {exp.path}")

    async def test_interactive_page_registry(self):
        """Verify interactive pages registry structure."""
        job_id = "test_registry_job"
        ACTIVE_INTERACTIVE_PAGES[job_id] = {"current_url": "https://example.com"}
        self.assertIn(job_id, ACTIVE_INTERACTIVE_PAGES)
        self.assertEqual(ACTIVE_INTERACTIVE_PAGES[job_id]["current_url"], "https://example.com")
        del ACTIVE_INTERACTIVE_PAGES[job_id]


if __name__ == "__main__":
    unittest.main()
