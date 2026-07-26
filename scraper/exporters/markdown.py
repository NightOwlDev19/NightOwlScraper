"""
scraper/exporters/markdown.py
------------------------------
HTML → Markdown conversion.

Pipeline:
  1. Retrieve page HTML via Playwright
  2. Parse with BeautifulSoup and strip boilerplate (nav, footer, scripts…)
  3. Convert the cleaned body to Markdown with markdownify
  4. Prepend a YAML front-matter block with page metadata
  5. Write to disk
"""

from __future__ import annotations

import re
import textwrap
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from bs4 import BeautifulSoup, Comment
from markdownify import markdownify as md
from playwright.async_api import Page

from scraper.utils import file_size

if TYPE_CHECKING:
    pass


# HTML tags whose entire content is stripped before conversion
_STRIP_TAGS = {
    "script", "style", "noscript", "iframe",
    "nav", "footer", "aside", "header",
    "form", "button", "svg", "canvas",
}


def _clean_html(html: str) -> BeautifulSoup:
    """
    Parse *html* and remove boilerplate elements that add noise to Markdown.
    Returns the cleaned BeautifulSoup tree.
    """
    soup = BeautifulSoup(html, "lxml")

    # Remove boilerplate tags
    for tag in soup.find_all(_STRIP_TAGS):
        tag.decompose()

    # Remove HTML comments
    for comment in soup.find_all(string=lambda t: isinstance(t, Comment)):
        comment.extract()

    # Remove hidden elements
    for tag in soup.find_all(style=re.compile(r"display\s*:\s*none", re.I)):
        tag.decompose()

    return soup


def _extract_meta(soup: BeautifulSoup, url: str) -> dict[str, str]:
    """Extract page-level metadata from the parsed soup."""
    title = soup.title.string.strip() if soup.title and soup.title.string else ""

    def meta(name: str) -> str:
        tag = (
            soup.find("meta", attrs={"name": name})
            or soup.find("meta", attrs={"property": f"og:{name}"})
        )
        return (tag.get("content") or "").strip() if tag else ""

    return {
        "title":       title,
        "description": meta("description"),
        "url":         url,
        "scraped_at":  datetime.now(timezone.utc).isoformat(),
    }


def _build_frontmatter(meta: dict[str, str]) -> str:
    """Return a YAML front-matter block."""
    lines = ["---"]
    for key, value in meta.items():
        # Escape quotes inside values
        safe_value = str(value).replace('"', '\\"')
        lines.append(f'{key}: "{safe_value}"')
    lines.append("---\n")
    return "\n".join(lines)


def _clean_markdown(raw: str) -> str:
    """Post-process markdownify output: collapse blank lines, strip trailing spaces."""
    # Collapse 3+ consecutive blank lines to 2
    cleaned = re.sub(r"\n{3,}", "\n\n", raw)
    # Strip trailing whitespace from each line
    cleaned = "\n".join(line.rstrip() for line in cleaned.splitlines())
    return cleaned.strip()


async def export_markdown(page: Page, output_path: Path, url: str = "") -> int:
    """
    Convert the current *page* HTML to Markdown and write it to *output_path*.

    Parameters
    ----------
    page        : Playwright Page object (must already be navigated)
    output_path : destination .md file path
    url         : original URL — included in front-matter

    Returns
    -------
    int : file size in bytes
    """
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    html = await page.content()
    soup = _clean_html(html)

    # Build front-matter from metadata
    meta = _extract_meta(soup, url)
    front_matter = _build_frontmatter(meta)

    # Find the most content-rich element to convert
    body = soup.find("main") or soup.find("article") or soup.find("body") or soup

    # Convert to Markdown
    raw_md = md(
        str(body),
        heading_style="ATX",       # use # headings
        bullets="-",               # use - for unordered lists
        strip=["a"],               # keep links (don't pass 'a' to strip)
        newline_style="backslash",
    )

    # Don't strip links — override: convert with links kept
    raw_md = md(
        str(body),
        heading_style="ATX",
        bullets="-",
        newline_style="backslash",
    )

    cleaned = _clean_markdown(raw_md)
    final = front_matter + "\n" + cleaned + "\n"

    output_path.write_text(final, encoding="utf-8")
    return file_size(output_path)
