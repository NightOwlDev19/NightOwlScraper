"""
backend/main.py
---------------
FastAPI server interface for the NightOwlScraper core.
Provides endpoints for initiating scrapers, listing jobs, and downloading results.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import sys
import time
import uuid
import asyncio

if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())


def win_proactor_loop_factory() -> asyncio.AbstractEventLoop:
    """Custom event loop factory for Uvicorn on Windows to force ProactorEventLoop with noise filter."""
    loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
    
    def custom_exception_handler(loop, context):
        exception = context.get("exception")
        message = context.get("message", "")
        # Filter transient Windows IOCP socket accept errors during Uvicorn hot reloads
        if isinstance(exception, OSError) and getattr(exception, "winerror", None) == 87:
            return
        if "Accept failed on a socket" in message:
            return
        loop.default_exception_handler(context)

    loop.set_exception_handler(custom_exception_handler)
    return loop


from pathlib import Path
from typing import Any, Dict, List, Optional

import os
import aiofiles
from dotenv import load_dotenv

# Load .env configuration from backend directory
env_path = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path=env_path)

# Add mimetypes mapping for MHTML files
mimetypes.add_type("message/rfc822", ".mhtml")

# Add project root to sys.path to allow importing scraper
project_root = Path(__file__).resolve().parent.parent
if str(project_root) not in sys.path:
    sys.path.insert(0, str(project_root))

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles


from scraper import (
    ExportFormat,
    ImageFormat,
    PageSize,
    ScraperEngine,
    ScrapeOptions,
    ScrapeRequest,
    ScrapeResult,
    trigger_manual_capture,
    trigger_cancel_job,
    get_active_session,
)
from scraper.engine import ACTIVE_INTERACTIVE_PAGES
from scraper.utils import url_to_filename

# Set up logging
logging.basicConfig(level=logging.INFO)
log = logging.getLogger(__name__)

app = FastAPI(
    title="NightOwlScraper API",
    description="Backend API to run Playwright-based scraping and export jobs",
    version="1.0.0",
)

# Enable CORS for Next.js frontend running on http://localhost:3000
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # In local dev environment, permit all origins
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Load server directory settings from environment
output_dir_env = os.getenv("OUTPUT_DIR", "output")
OUTPUT_DIR = project_root / output_dir_env if not Path(output_dir_env).is_absolute() else Path(output_dir_env)
OUTPUT_DIR.mkdir(exist_ok=True)

# Serve scraped output files statically (pdf/ image/ md)
app.mount("/static", StaticFiles(directory=str(OUTPUT_DIR)), name="static")


def get_default_scrape_options() -> ScrapeOptions:
    """Construct ScrapeOptions initialized with default values from environment variables."""
    formats_str = os.getenv("DEFAULT_FORMATS", "image")
    formats = []
    for fmt_item in formats_str.split(","):
        fmt_item = fmt_item.strip()
        if fmt_item:
            try:
                formats.append(ExportFormat(fmt_item))
            except ValueError:
                pass
    if not formats:
        formats = [ExportFormat.IMAGE]

    return ScrapeOptions(
        user_agent=os.getenv("DEFAULT_USER_AGENT") or None,
        viewport_width=int(os.getenv("DEFAULT_VIEWPORT_WIDTH", "1280")),
        viewport_height=int(os.getenv("DEFAULT_VIEWPORT_HEIGHT", "800")),
        javascript_enabled=os.getenv("DEFAULT_JAVASCRIPT_ENABLED", "true").lower() in ("true", "1", "yes"),
        wait_until=os.getenv("DEFAULT_WAIT_UNTIL", "networkidle"),
        extra_wait_ms=int(os.getenv("DEFAULT_EXTRA_WAIT_MS", "0")),
        timeout_ms=int(os.getenv("DEFAULT_TIMEOUT_MS", "30000")),
        headless=os.getenv("DEFAULT_HEADLESS", "true").lower() in ("true", "1", "yes"),
        interactive=os.getenv("DEFAULT_INTERACTIVE", "false").lower() in ("true", "1", "yes"),
        formats=formats,
        full_page=os.getenv("DEFAULT_FULL_PAGE", "true").lower() in ("true", "1", "yes"),
        image_format=ImageFormat(os.getenv("DEFAULT_IMAGE_FORMAT", "png")),
        page_size=PageSize(os.getenv("DEFAULT_PAGE_SIZE", "A4")),
        pdf_print_background=os.getenv("DEFAULT_PDF_PRINT_BACKGROUND", "true").lower() in ("true", "1", "yes"),
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/config/defaults", response_model=ScrapeOptions)
async def get_config_defaults() -> ScrapeOptions:
    """Return default ScrapeOptions initialized from .env configuration."""
    return get_default_scrape_options()


@app.post("/api/jobs/{job_id}/trigger")
async def trigger_job_capture(job_id: str):
    """Trigger manual capture for an in-progress interactive scrape job."""
    success = trigger_manual_capture(job_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"No active interactive job found for ID: {job_id}")
    return {"detail": "Capture signal triggered successfully", "job_id": job_id}


@app.post("/api/jobs/trigger-active")
async def trigger_any_active_job():
    """Trigger manual capture for any currently active interactive scrape job."""
    for job_id in list(ACTIVE_INTERACTIVE_PAGES.keys()):
        if trigger_manual_capture(job_id):
            return {"detail": "Capture signal triggered successfully", "job_id": job_id}
    raise HTTPException(status_code=404, detail="No active interactive job found")


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str):
    """Stop/cancel an in-progress scrape job immediately without taking screenshots or exporting files."""
    success = trigger_cancel_job(job_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"No active job found for ID: {job_id}")
    return {"detail": "Job stopped successfully", "job_id": job_id}


@app.websocket("/ws/browser/{job_id}")
async def browser_websocket(websocket: WebSocket, job_id: str):
    """
    WebSocket endpoint for interactive live browser view.

    Protocol (JSON messages):
      Server → Client:
        {"type": "init",  "width": int, "height": int}   – sent on connect
        {"type": "frame", "data": "<base64 jpeg>"}       – screencast frame
        {"type": "url",   "url": str}                    – current page URL update

      Client → Server:
        {"type": "mouse",  "eventType": str, "x": int, "y": int,
         "button": str, "clickCount": int}               – mouse event
        {"type": "scroll", "x": int, "y": int,
         "deltaX": float, "deltaY": float}               – scroll event
        {"type": "key",    "eventType": str, "key": str,
         "code": str, "text": str}                       – keyboard event
        {"type": "capture"}                              – trigger capture now
        {"type": "navigate", "url": str}                 – navigate to URL
    """
    import json
    import base64

    await websocket.accept()

    # Wait up to 30 s for the scrape job to register itself
    deadline = asyncio.get_event_loop().time() + 30
    while asyncio.get_event_loop().time() < deadline:
        session = get_active_session(job_id)
        if session:
            break
        await asyncio.sleep(0.2)
    else:
        await websocket.send_json({"type": "error", "detail": "No active session found for this job"})
        await websocket.close()
        return

    page   = session["page"]
    cdp    = session["cdp"]
    width  = session["width"]
    height = session["height"]

    # Send viewport info to client
    await websocket.send_json({"type": "init", "width": width, "height": height})
    await websocket.send_json({"type": "url",  "url": page.url})

    # Frame queue — CDP screencast pushes frames in; sender task pops them
    frame_queue: asyncio.Queue = asyncio.Queue(maxsize=4)

    def on_screencast_frame(params):
        """CDP Page.screencastFrame event handler."""
        data = params.get("data", "")
        session_id = params.get("sessionId", 0)
        # Acknowledge immediately so CDP doesn't stall
        asyncio.ensure_future(cdp.send("Page.screencastFrameAck", {"sessionId": session_id}))
        # Drop oldest frame if queue is full (non-blocking)
        if frame_queue.full():
            try:
                frame_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        asyncio.ensure_future(frame_queue.put(data))

    cdp.on("Page.screencastFrame", on_screencast_frame)

    try:
        # Start screencast — JPEG at 80% quality, capped at viewport size
        await cdp.send("Page.startScreencast", {
            "format":       "jpeg",
            "quality":      80,
            "maxWidth":     width,
            "maxHeight":    height,
            "everyNthFrame": 1,
        })

        async def send_frames():
            """Continuously forward frames from the queue to the WebSocket client."""
            while True:
                try:
                    frame_b64 = await asyncio.wait_for(frame_queue.get(), timeout=2.0)
                    await websocket.send_json({"type": "frame", "data": frame_b64})
                    # Also send updated URL if it changed
                    current_url = page.url
                    if session.get("current_url") != current_url:
                        session["current_url"] = current_url
                        await websocket.send_json({"type": "url", "url": current_url})
                except asyncio.TimeoutError:
                    continue
                except Exception:
                    break

        async def receive_events():
            """Receive input events from the client and forward them to CDP."""
            while True:
                try:
                    raw = await websocket.receive_text()
                    msg = json.loads(raw)
                except (WebSocketDisconnect, Exception):
                    break

                msg_type = msg.get("type")

                if msg_type == "capture":
                    trigger_manual_capture(job_id)

                elif msg_type == "stop" or msg_type == "cancel":
                    trigger_cancel_job(job_id)
                    break

                elif msg_type == "navigate":
                    nav_url = msg.get("url", "").strip()
                    if nav_url:
                        try:
                            await page.goto(nav_url, wait_until="load", timeout=30_000)
                            await websocket.send_json({"type": "url", "url": page.url})
                        except Exception as e:
                            log.warning("[%s] WS navigate error: %s", job_id, e)

                elif msg_type == "mouse":
                    x  = int(msg.get("x", 0))
                    y  = int(msg.get("y", 0))
                    ev = msg.get("eventType", "mouseMoved")
                    btn = msg.get("button", "none")
                    cc  = int(msg.get("clickCount", 0))
                    try:
                        await cdp.send("Input.dispatchMouseEvent", {
                            "type":       ev,
                            "x":          x,
                            "y":          y,
                            "button":     btn,
                            "clickCount": cc,
                            "modifiers":  0,
                        })
                    except Exception:
                        pass

                elif msg_type == "scroll":
                    x  = int(msg.get("x", 0))
                    y  = int(msg.get("y", 0))
                    dx = float(msg.get("deltaX", 0))
                    dy = float(msg.get("deltaY", 0))
                    try:
                        await cdp.send("Input.dispatchMouseEvent", {
                            "type":        "mouseWheel",
                            "x":           x,
                            "y":           y,
                            "deltaX":      dx,
                            "deltaY":      dy,
                            "modifiers":   0,
                            "pointerType": "mouse",
                        })
                    except Exception:
                        pass

                elif msg_type == "key":
                    ev_type  = msg.get("eventType", "keyDown")
                    key      = msg.get("key",  "")
                    code     = msg.get("code", "")
                    text     = msg.get("text", "")
                    key_code = int(msg.get("keyCode", 0))

                    if not key_code:
                        KEY_CODE_MAP = {
                            "Backspace": 8, "Tab": 9, "Enter": 13, "Escape": 27,
                            "Space": 32, " ": 32, "PageUp": 33, "PageDown": 34,
                            "End": 35, "Home": 36, "ArrowLeft": 37, "ArrowUp": 38,
                            "ArrowRight": 39, "ArrowDown": 40, "Delete": 46,
                        }
                        key_code = KEY_CODE_MAP.get(key, 0)

                    try:
                        await cdp.send("Input.dispatchKeyEvent", {
                            "type":                  ev_type,
                            "key":                   key,
                            "code":                  code,
                            "text":                  text,
                            "unmodifiedText":        text,
                            "nativeVirtualKeyCode":  key_code,
                            "windowsVirtualKeyCode": key_code,
                        })
                    except Exception:
                        pass

        # Run frame sender and event receiver concurrently
        sender   = asyncio.ensure_future(send_frames())
        receiver = asyncio.ensure_future(receive_events())
        done, pending = await asyncio.wait(
            [sender, receiver], return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()

    except WebSocketDisconnect:
        pass
    except Exception as exc:
        log.error("[%s] WebSocket browser error: %s", job_id, exc)
    finally:
        try:
            await cdp.send("Page.stopScreencast")
        except Exception:
            pass
        cdp.remove_listener("Page.screencastFrame", on_screencast_frame)
        try:
            await websocket.close()
        except Exception:
            pass
        log.info("[%s] Browser WebSocket disconnected", job_id)




# In-memory store for background job results (job_id → ScrapeResult or None when in progress)
_background_jobs: Dict[str, Optional[ScrapeResult]] = {}


async def save_job_result(job_id: str, result: ScrapeResult) -> None:
    """Save execution details of a job to the output directory asynchronously."""
    job_dir = OUTPUT_DIR / job_id
    try:
        await asyncio.to_thread(job_dir.mkdir, exist_ok=True)
        result_file = job_dir / "result.json"
        async with aiofiles.open(result_file, "w", encoding="utf-8") as f:
            await f.write(result.model_dump_json(indent=2))
    except Exception as e:
        log.error("Failed to write result.json [%s]: %s", job_id, e)


@app.post("/api/scrape/start")
async def start_scrape_background(request: ScrapeRequest):
    """
    Start a scrape job in the background and immediately return the job_id.
    The caller should then connect to /ws/browser/{job_id} for live view,
    and poll /api/jobs/{job_id}/status for completion.
    """
    url = request.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL cannot be empty")

    job_id = f"{url_to_filename(url)}-{uuid.uuid4().hex[:6]}"
    log.info("Starting background scrape job: %s for URL: %s", job_id, url)
    _background_jobs[job_id] = None  # mark as in-progress

    async def run_job():
        try:
            async with ScraperEngine(headless=True) as engine:
                result = await engine.scrape(request, job_id, OUTPUT_DIR)
        except Exception as e:
            log.exception("Background scrape error [%s]: %s", job_id, e)
            result = ScrapeResult(
                url=url, job_id=job_id, success=False,
                error=str(e), created_at=time.time()
            )
        _background_jobs[job_id] = result
        await save_job_result(job_id, result)

    asyncio.create_task(run_job())
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}/status")
async def get_job_status(job_id: str):
    """
    Poll the status of a background job started via /api/scrape/start.
    Returns {"status": "running"} while in progress,
    or {"status": "done", "result": <ScrapeResult>} when finished.
    """
    if job_id not in _background_jobs:
        # Try loading from disk (historical job)
        result_file = OUTPUT_DIR / job_id / "result.json"
        exists = await asyncio.to_thread(result_file.exists)
        if exists:
            async with aiofiles.open(result_file, "r", encoding="utf-8") as f:
                content = await f.read()
            data = json.loads(content)
            return {"status": "done", "result": data}
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    result = _background_jobs[job_id]
    if result is None:
        return {"status": "running", "job_id": job_id}

    # Job finished — clean up in-memory entry
    del _background_jobs[job_id]
    return {"status": "done", "result": result.model_dump()}


@app.post("/api/scrape", response_model=ScrapeResult)
async def run_scrape(request: ScrapeRequest) -> ScrapeResult:
    """
    Run the scraper for a given URL and export configuration.
    Persists results to the file system.
    """
    url = request.url.strip()
    if not url:
        raise HTTPException(status_code=400, detail="URL cannot be empty")
        
    # Generate unique job ID using URL slug + random suffix
    job_id = f"{url_to_filename(url)}-{uuid.uuid4().hex[:6]}"
    log.info("Starting scrape job: %s for URL: %s", job_id, url)
    
    try:
        async with ScraperEngine(headless=request.options.headless) as engine:
            result = await engine.scrape(request, job_id, OUTPUT_DIR)
    except Exception as e:
        log.exception("Unexpected error in ScraperEngine: %s", e)
        raise HTTPException(status_code=500, detail=f"Internal scraping error: {e}")
        
    await save_job_result(job_id, result)
        
    return result




@app.get("/api/jobs", response_model=List[ScrapeResult])
async def get_jobs() -> List[ScrapeResult]:
    """Retrieve all historical scrapings sorted by creation date."""
    jobs: List[ScrapeResult] = []
    exists = await asyncio.to_thread(OUTPUT_DIR.exists)
    if not exists:
        return jobs
        
    def list_job_dirs():
        return [d for d in OUTPUT_DIR.iterdir() if d.is_dir()]
        
    job_dirs = await asyncio.to_thread(list_job_dirs)
    
    async def load_job(job_dir) -> Optional[ScrapeResult]:
        result_file = job_dir / "result.json"
        exists = await asyncio.to_thread(result_file.exists)
        if not exists:
            return None
        try:
            async with aiofiles.open(result_file, "r", encoding="utf-8") as f:
                content = await f.read()
            data = json.loads(content)
            return ScrapeResult.model_validate(data)
        except Exception as e:
            log.warning("Could not read result file at %s: %s", result_file, e)
            return None
            
    tasks = [load_job(d) for d in job_dirs]
    results = await asyncio.gather(*tasks)
    jobs = [r for r in results if r is not None]
                    
    # Return newest jobs first
    jobs.sort(key=lambda x: x.created_at or 0.0, reverse=True)
    return jobs


@app.get("/api/jobs/{job_id}", response_model=ScrapeResult)
async def get_job(job_id: str) -> ScrapeResult:
    """Retrieve result configuration for a single job."""
    job_dir = OUTPUT_DIR / job_id
    result_file = job_dir / "result.json"
    
    exists = await asyncio.to_thread(result_file.exists)
    if not exists:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
        
    try:
        async with aiofiles.open(result_file, "r", encoding="utf-8") as f:
            content = await f.read()
        data = json.loads(content)
        return ScrapeResult.model_validate(data)
    except Exception as e:
        log.error("Error reading result.json for %s: %s", job_id, e)
        raise HTTPException(status_code=500, detail="Error reading job result details")


@app.delete("/api/jobs/{job_id}", status_code=204)
async def delete_job(job_id: str) -> None:
    """
    Permanently delete a job and all its exported files from disk.
    Returns 204 No Content on success, 404 if the job does not exist.
    """
    import shutil

    job_dir = OUTPUT_DIR / job_id
    exists = await asyncio.to_thread(job_dir.exists)
    is_dir = await asyncio.to_thread(job_dir.is_dir)
    if not exists or not is_dir:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")

    try:
        await asyncio.to_thread(shutil.rmtree, job_dir)
        log.info("Deleted job directory: %s", job_dir)
    except Exception as e:
        log.error("Failed to delete job %s: %s", job_id, e)
        raise HTTPException(status_code=500, detail=f"Failed to delete job: {e}")


# Serve scraped mhtml files statically
@app.get("/api/jobs/{job_id}/mhtml-preview")
async def get_mhtml_preview(job_id: str):
    """
    Reads the MHTML archive for job_id, decodes it, inlines all images/CSS assets
    into a single HTML file, and serves it as inline HTML. This bypasses browser security
    blocks that prevent directly rendering message/rfc822 documents.
    """
    import email
    import base64
    from fastapi import Response
    
    job_dir = OUTPUT_DIR / job_id
    exists = await asyncio.to_thread(job_dir.exists)
    if not exists:
        raise HTTPException(status_code=404, detail="Job directory not found")
        
    # Find the .mhtml file in the job directory
    def find_mhtml_files():
        return list(job_dir.glob("*.mhtml"))
        
    mhtml_files = await asyncio.to_thread(find_mhtml_files)
    if not mhtml_files:
        raise HTTPException(status_code=404, detail="No MHTML archive found for this job")
        
    mhtml_path = mhtml_files[0]
    
    try:
        async with aiofiles.open(mhtml_path, "rb") as f:
            mhtml_bytes = await f.read()
            
        def parse_and_inline_mhtml(content_bytes: bytes) -> str:
            import email
            import base64
            import re
            from urllib.parse import urljoin
            from bs4 import BeautifulSoup

            msg = email.message_from_bytes(content_bytes)
            resources = {}
            html_part = None
            
            for part in msg.walk():
                content_type = part.get_content_type()
                location = part.get("Content-Location")
                if not location:
                    continue
                    
                try:
                    payload = part.get_payload(decode=True)
                    if payload is None:
                        continue
                except Exception:
                    continue
                    
                if content_type == "text/html" and html_part is None:
                    html_part = part
                else:
                    resources[location] = {
                        "type": content_type,
                        "data": payload
                    }
                    
            if html_part is None:
                raise ValueError("No HTML document found in MHTML archive")
                
            base_url = html_part.get("Content-Location")
            charset = html_part.get_content_charset() or "utf-8"
            html_content = html_part.get_payload(decode=True).decode(charset, errors="replace")
            
            # Inline styles and sub-assets within stylesheets
            css_url_pattern = re.compile(r'url\(\s*[\'"]?([^\'")]+)[\'"]?\s*\)')
            
            for css_url, res in list(resources.items()):
                if res["type"] == "text/css":
                    css_text = res["data"].decode("utf-8", errors="replace")
                    
                    def replace_css_url(match):
                        original_url = match.group(0)
                        relative_url = match.group(1).strip()
                        if relative_url.startswith("data:") or relative_url.startswith("#"):
                            return original_url
                        
                        resolved_url = urljoin(css_url, relative_url)
                        if resolved_url in resources:
                            asset = resources[resolved_url]
                            b64_data = base64.b64encode(asset["data"]).decode("utf-8")
                            return f"url('data:{asset['type']};base64,{b64_data}')"
                        return original_url
                    
                    updated_css_text = css_url_pattern.sub(replace_css_url, css_text)
                    res["data"] = updated_css_text.encode("utf-8", errors="replace")

            # Parse HTML and inline attributes referencing resources
            soup = BeautifulSoup(html_content, "html.parser")
            
            def get_data_uri(resource_url: str) -> Optional[str]:
                resolved_url = urljoin(base_url, resource_url)
                if resolved_url in resources:
                    res = resources[resolved_url]
                    b64_data = base64.b64encode(res["data"]).decode("utf-8")
                    return f"data:{res['type']};base64,{b64_data}"
                return None

            # Resolve <link href="...">
            for link in soup.find_all("link"):
                href = link.get("href")
                if href:
                    data_uri = get_data_uri(href)
                    if data_uri:
                        link["href"] = data_uri

            # Resolve <img src="..." srcset="...">
            for img in soup.find_all("img"):
                src = img.get("src")
                if src:
                    data_uri = get_data_uri(src)
                    if data_uri:
                        img["src"] = data_uri
                
                srcset = img.get("srcset")
                if srcset:
                    new_srcset_parts = []
                    for part in srcset.split(","):
                        part = part.strip()
                        if not part:
                            continue
                        subparts = part.split()
                        if subparts:
                            img_url = subparts[0]
                            data_uri = get_data_uri(img_url)
                            if data_uri:
                                subparts[0] = data_uri
                            new_srcset_parts.append(" ".join(subparts))
                    if new_srcset_parts:
                        img["srcset"] = ", ".join(new_srcset_parts)

            # Resolve <script src="...">
            for script in soup.find_all("script"):
                src = script.get("src")
                if src:
                    data_uri = get_data_uri(src)
                    if data_uri:
                        script["src"] = data_uri

            # Resolve <source src="..." srcset="...">
            for source in soup.find_all("source"):
                src = source.get("src")
                if src:
                    data_uri = get_data_uri(src)
                    if data_uri:
                        source["src"] = data_uri
                
                srcset = source.get("srcset")
                if srcset:
                    new_srcset_parts = []
                    for part in srcset.split(","):
                        part = part.strip()
                        if not part:
                            continue
                        subparts = part.split()
                        if subparts:
                            img_url = subparts[0]
                            data_uri = get_data_uri(img_url)
                            if data_uri:
                                subparts[0] = data_uri
                            new_srcset_parts.append(" ".join(subparts))
                    if new_srcset_parts:
                        source["srcset"] = ", ".join(new_srcset_parts)

            # Resolve inline style attributes
            for tag in soup.find_all(attrs={"style": True}):
                style_attr = tag["style"]
                
                def replace_style_url(match):
                    original_url = match.group(0)
                    relative_url = match.group(1).strip()
                    if relative_url.startswith("data:") or relative_url.startswith("#"):
                        return original_url
                    
                    resolved_url = urljoin(base_url, relative_url)
                    if resolved_url in resources:
                        asset = resources[resolved_url]
                        b64_data = base64.b64encode(asset["data"]).decode("utf-8")
                        return f"url('data:{asset['type']};base64,{b64_data}')"
                    return original_url
                    
                tag["style"] = css_url_pattern.sub(replace_style_url, style_attr)

            return str(soup)

        html_content = await asyncio.to_thread(parse_and_inline_mhtml, mhtml_bytes)
        return Response(content=html_content, media_type="text/html")
        
    except ValueError as ve:
        raise HTTPException(status_code=422, detail=str(ve))
    except Exception as e:
        log.error("Failed to parse MHTML preview for %s: %s", job_id, e)
        raise HTTPException(status_code=500, detail=f"Failed to generate MHTML preview: {e}")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend.main:app", host="127.0.0.1", port=8000, reload=True, loop="backend.main:win_proactor_loop_factory")



