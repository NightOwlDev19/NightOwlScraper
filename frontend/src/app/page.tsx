"use client";

import React, { useState, useEffect, useRef, useCallback } from "react";
import styles from "./page.module.css";

interface ExportedFile {
  format: string;
  path: string;
  size_bytes: number;
  url: string;
}

interface PageMeta {
  title: string;
  description: string;
  canonical_url: string;
  language: string;
  num_links: number;
  num_images: number;
}

interface ScrapeResult {
  url: string;
  job_id: string;
  success: boolean;
  error?: string;
  meta?: PageMeta;
  exports: ExportedFile[];
  created_at?: number;
}

export default function ScraperDashboard() {
  const BACKEND_URL = "http://localhost:8000";

  // Form State
  const [url, setUrl] = useState("");
  const [formats, setFormats] = useState<string[]>(["image", "md"]);
  const [fullPage, setFullPage] = useState(true);
  const [javascriptEnabled, setJavascriptEnabled] = useState(true);
  const [viewportWidth, setViewportWidth] = useState(1280);
  const [viewportHeight, setViewportHeight] = useState(800);
  const [waitUntil, setWaitUntil] = useState("networkidle");
  const [extraWaitMs, setExtraWaitMs] = useState(0);
  const [pageSize, setPageSize] = useState("A4");
  const [pdfPrintBackground, setPdfPrintBackground] = useState(true);
  const [imageFormat, setImageFormat] = useState("png");
  const [userAgent, setUserAgent] = useState("");
  const [timeoutMs, setTimeoutMs] = useState(30000);
  const [livePreview, setLivePreview] = useState(true);
  const [interactive, setInteractive] = useState(false);

  // Live browser panel state
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [browserPanelActive, setBrowserPanelActive] = useState(false);
  const [browserUrl, setBrowserUrl] = useState("");
  const [liveBrowserSize, setLiveBrowserSize] = useState({ width: 1280, height: 800 });
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  
  // UI State
  const [activeNav, setActiveNav] = useState<"scrape" | "history">("scrape");
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [isLoading, setIsLoading] = useState(false);
  const [loadingStep, setLoadingStep] = useState("");
  const [error, setError] = useState("");
  const [currentResult, setCurrentResult] = useState<ScrapeResult | null>(null);
  const [jobs, setJobs] = useState<ScrapeResult[]>([]);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [deletingJobId, setDeletingJobId] = useState<string | null>(null);

  // Previews State
  const [activePreviewTab, setActivePreviewTab] = useState<"visual" | "markdown" | "metadata" | "pdf" | "mhtml">("visual");
  const [markdownContent, setMarkdownContent] = useState("");
  const [isLoadingMarkdown, setIsLoadingMarkdown] = useState(false);

  // Fetch past scraping jobs
  const fetchJobs = async () => {
    try {
      const res = await fetch(`${BACKEND_URL}/api/jobs`);
      if (res.ok) {
        const data = await res.json();
        setJobs(data);
      }
    } catch (err) {
      console.error("Failed to load historical scrapings:", err);
    }
  };

  useEffect(() => {
    fetchJobs();
    
    // Load config defaults from .env via backend API
    fetch(`${BACKEND_URL}/api/config/defaults`)
      .then((res) => {
        if (res.ok) return res.json();
        throw new Error("Failed to load defaults");
      })
      .then((defaults) => {
        if (defaults.formats) setFormats(defaults.formats);
        if (defaults.full_page !== undefined) setFullPage(defaults.full_page);
        if (defaults.javascript_enabled !== undefined) setJavascriptEnabled(defaults.javascript_enabled);
        if (defaults.viewport_width) setViewportWidth(defaults.viewport_width);
        if (defaults.viewport_height) setViewportHeight(defaults.viewport_height);
        if (defaults.wait_until) setWaitUntil(defaults.wait_until);
        if (defaults.extra_wait_ms !== undefined) setExtraWaitMs(defaults.extra_wait_ms);
        if (defaults.timeout_ms !== undefined) setTimeoutMs(defaults.timeout_ms);
        if (defaults.interactive !== undefined) setInteractive(defaults.interactive);
        if (defaults.page_size) setPageSize(defaults.page_size);
        if (defaults.pdf_print_background !== undefined) setPdfPrintBackground(defaults.pdf_print_background);
        if (defaults.image_format) setImageFormat(defaults.image_format);
        if (defaults.user_agent !== undefined) setUserAgent(defaults.user_agent || "");
      })
      .catch((err) => console.warn("Failed to load backend defaults, using local fallbacks:", err));
  }, []);

  // Fetch markdown preview content when needed
  const getMarkdownExport = (exports: ExportedFile[]): ExportedFile | undefined => {
    return exports.find(e => e.format === "md");
  };

  const getImageExport = (exports: ExportedFile[]): ExportedFile | undefined => {
    return exports.find(e => e.format === "image");
  };

  const getPDFExport = (exports: ExportedFile[]): ExportedFile | undefined => {
    return exports.find(e => e.format === "pdf");
  };

  const getMHTMLExport = (exports: ExportedFile[]): ExportedFile | undefined => {
    return exports.find(e => e.format === "mhtml");
  };

  useEffect(() => {
    if (!currentResult) {
      setMarkdownContent("");
      return;
    }
    const mdExport = getMarkdownExport(currentResult.exports);
    if (mdExport) {
      setIsLoadingMarkdown(true);
      fetch(`${BACKEND_URL}${mdExport.url}`)
        .then(res => (res.ok ? res.text() : "Failed to load markdown text."))
        .then(text => {
          setMarkdownContent(text);
          setIsLoadingMarkdown(false);
        })
        .catch(err => {
          setMarkdownContent(`Failed to fetch markdown file: ${err.message}`);
          setIsLoadingMarkdown(false);
        });
    } else {
      setMarkdownContent("");
    }

    // Set default preview tab
    const imageExport = getImageExport(currentResult.exports);
    const pdfExport = getPDFExport(currentResult.exports);
    const mhtmlExport = getMHTMLExport(currentResult.exports);
    if (imageExport) {
      setActivePreviewTab("visual");
    } else if (mdExport) {
      setActivePreviewTab("markdown");
    } else if (pdfExport) {
      setActivePreviewTab("pdf");
    } else if (mhtmlExport) {
      setActivePreviewTab("mhtml");
    } else {
      setActivePreviewTab("metadata");
    }
  }, [currentResult]);

  // ── Live browser WebSocket connection ──────────────────────────────
  const startLiveBrowser = useCallback((jobId: string, vw: number, vh: number) => {
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    const wsProto = BACKEND_URL.startsWith("https") ? "wss" : "ws";
    const wsHost = BACKEND_URL.replace(/^https?:\/\//, "");
    const WS_URL = `${wsProto}://${wsHost}/ws/browser/${jobId}`;
    const ws = new WebSocket(WS_URL);
    wsRef.current = ws;
    setBrowserUrl("");
    setBrowserPanelActive(true);

    ws.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "init") {
          setLiveBrowserSize({ width: msg.width, height: msg.height });
        } else if (msg.type === "url") {
          setBrowserUrl(msg.url);
        } else if (msg.type === "frame") {
          const canvas = canvasRef.current;
          if (!canvas) return;
          const ctx = canvas.getContext("2d");
          if (!ctx) return;
          // Draw JPEG frame onto canvas
          if (!imgRef.current) imgRef.current = new Image();
          const img = imgRef.current;
          img.onload = () => {
            canvas.width  = img.naturalWidth  || canvas.width;
            canvas.height = img.naturalHeight || canvas.height;
            ctx.drawImage(img, 0, 0);
          };
          img.src = `data:image/jpeg;base64,${msg.data}`;
        }
      } catch (_) {}
    };

    ws.onclose = () => {
      setBrowserPanelActive(false);
      wsRef.current = null;
    };

    ws.onerror = (e) => {
      console.error("Browser WS error", e);
    };
  }, []);

  // Cleanup WS on unmount
  useEffect(() => {
    return () => {
      wsRef.current?.close();
    };
  }, []);

  // ── Canvas mouse / keyboard event forwarding ────────────────────────
  const sendWS = useCallback((msg: object) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(msg));
    }
  }, []);

  const scaleCoords = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const canvas = canvasRef.current;
    if (!canvas) return { x: 0, y: 0 };
    const rect = canvas.getBoundingClientRect();
    const scaleX = liveBrowserSize.width  / rect.width;
    const scaleY = liveBrowserSize.height / rect.height;
    return {
      x: Math.round((e.clientX - rect.left) * scaleX),
      y: Math.round((e.clientY - rect.top)  * scaleY),
    };
  }, [liveBrowserSize]);

  const onCanvasMouseMove = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const { x, y } = scaleCoords(e);
    sendWS({ type: "mouse", eventType: "mouseMoved", x, y, button: "none", clickCount: 0 });
  }, [scaleCoords, sendWS]);

  const onCanvasMouseDown = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const { x, y } = scaleCoords(e);
    const btn = e.button === 2 ? "right" : e.button === 1 ? "middle" : "left";
    sendWS({ type: "mouse", eventType: "mousePressed",  x, y, button: btn, clickCount: 1 });
  }, [scaleCoords, sendWS]);

  const onCanvasMouseUp = useCallback((e: React.MouseEvent<HTMLCanvasElement>) => {
    const { x, y } = scaleCoords(e);
    const btn = e.button === 2 ? "right" : e.button === 1 ? "middle" : "left";
    sendWS({ type: "mouse", eventType: "mouseReleased", x, y, button: btn, clickCount: 1 });
  }, [scaleCoords, sendWS]);

  const onCanvasWheel = useCallback((e: React.WheelEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    const { x, y } = scaleCoords(e as unknown as React.MouseEvent<HTMLCanvasElement>);
    sendWS({ type: "scroll", x, y, deltaX: e.deltaX, deltaY: e.deltaY });
  }, [scaleCoords, sendWS]);

  const onCanvasKeyDown = useCallback((e: React.KeyboardEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    const isPrintable = e.key.length === 1;
    const textVal = isPrintable ? e.key : (e.key === "Enter" ? "\r" : "");
    sendWS({
      type: "key",
      eventType: "keyDown",
      key: e.key,
      code: e.code,
      keyCode: e.keyCode || 0,
      text: textVal,
    });
  }, [sendWS]);

  const onCanvasKeyUp = useCallback((e: React.KeyboardEvent<HTMLCanvasElement>) => {
    e.preventDefault();
    sendWS({
      type: "key",
      eventType: "keyUp",
      key: e.key,
      code: e.code,
      keyCode: e.keyCode || 0,
      text: "",
    });
  }, [sendWS]);

  const [navInputUrl, setNavInputUrl] = useState("");

  const handleNavNavigate = useCallback(() => {
    let target = navInputUrl.trim();
    if (!target.startsWith("http")) target = `https://${target}`;
    sendWS({ type: "navigate", url: target });
  }, [navInputUrl, sendWS]);

  const handleStopScrape = useCallback(async () => {
    if (activeJobId) {
      try {
        sendWS({ type: "stop" });
        await fetch(`${BACKEND_URL}/api/jobs/${activeJobId}/cancel`, { method: "POST" });
      } catch (err) {
        console.warn("Error sending cancel signal:", err);
      }
    }
    if (wsRef.current) {
      wsRef.current.close();
      wsRef.current = null;
    }
    setBrowserPanelActive(false);
    setIsLoading(false);
    setError("Scrape job stopped by user.");
  }, [activeJobId, sendWS]);


  const toggleFormat = (fmt: string) => {
    setFormats(prev =>
      prev.includes(fmt) ? prev.filter(f => f !== fmt) : [...prev, fmt]
    );
  };

  const handleScrape = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!url) return;

    setIsLoading(true);
    setError("");
    setCurrentResult(null);
    setSelectedJobId(null);
    setLoadingStep("Connecting to API and validating request...");

    const payload = {
      url: url,
      options: {
        user_agent: userAgent || null,
        viewport_width: viewportWidth,
        viewport_height: viewportHeight,
        javascript_enabled: javascriptEnabled,
        wait_until: waitUntil,
        extra_wait_ms: extraWaitMs,
        timeout_ms: timeoutMs,
        headless: true,
        interactive: interactive,
        formats: formats,
        full_page: fullPage,
        image_format: imageFormat,
        page_size: pageSize,
        pdf_print_background: pdfPrintBackground,
      },
    };

    const stepMessages = [
      "Launching headless Chromium browser instance...",
      "Configuring device dimensions and custom user-agent...",
      "Navigating to URL and waiting for network idle...",
      "Document loaded. Parsing DOM structure...",
      "Extracting links, images, and description metadata...",
      "Running file exporters (capturing formats)...",
      "Writing files and completing scrapings...",
    ];

    let currentStep = 0;
    setLoadingStep(stepMessages[currentStep]);
    const stepInterval = setInterval(() => {
      if (currentStep < stepMessages.length - 1) {
        currentStep++;
        setLoadingStep(stepMessages[currentStep]);
      }
    }, 2800);

    try {
      // ── Interactive / Live-preview path: start in background, open WS ──
      if (livePreview || interactive) {
        const startRes = await fetch(`${BACKEND_URL}/api/scrape/start`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (!startRes.ok) {
          const err = await startRes.json();
          throw new Error(err.detail || "Failed to start scrape job");
        }
        const { job_id } = await startRes.json();
        setActiveJobId(job_id);

        // Connect live browser WebSocket NOW (scrape is running in background)
        startLiveBrowser(job_id, viewportWidth, viewportHeight);

        // Poll for completion
        let resultData: ScrapeResult | null = null;
        while (!resultData) {
          await new Promise((r) => setTimeout(r, 800));
          const statusRes = await fetch(`${BACKEND_URL}/api/jobs/${job_id}/status`);
          if (!statusRes.ok) continue;
          const status = await statusRes.json();
          if (status.status === "done") {
            resultData = status.result as ScrapeResult;
          }
        }

        clearInterval(stepInterval);
        if (!resultData.success) {
          throw new Error(resultData.error || "Scraping completed but returned failure");
        }
        setCurrentResult(resultData);
        setSelectedJobId(resultData.job_id);
        setUrl("");
        fetchJobs();

      } else {
        // ── Standard synchronous path ──
        const res = await fetch(`${BACKEND_URL}/api/scrape`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });

        clearInterval(stepInterval);

        if (!res.ok) {
          const errorData = await res.json();
          throw new Error(errorData.detail || "Scrape job failed");
        }

        const resultData: ScrapeResult = await res.json();
        if (!resultData.success) {
          throw new Error(resultData.error || "Scraping completed but returned failure");
        }

        setCurrentResult(resultData);
        setSelectedJobId(resultData.job_id);
        setActiveJobId(resultData.job_id);
        setUrl("");
        fetchJobs();
      }
    } catch (err: any) {
      clearInterval(stepInterval);
      setError(err.message || "An unexpected error occurred during execution.");
    } finally {
      setIsLoading(false);
      setLoadingStep("");
      setBrowserPanelActive(false);
      if (wsRef.current) {
        wsRef.current.close();
        wsRef.current = null;
      }
    }
  };



  const selectJob = (job: ScrapeResult) => {
    setCurrentResult(job);
    setSelectedJobId(job.job_id);
    setError("");
  };

  const handleDeleteJob = async (jobId: string) => {
    setDeletingJobId(jobId);
    try {
      const res = await fetch(`${BACKEND_URL}/api/jobs/${jobId}`, { method: "DELETE" });
      if (!res.ok && res.status !== 204) {
        const data = await res.json().catch(() => ({}));
        throw new Error(data.detail || "Delete failed");
      }
      // If the currently-viewed job was deleted, clear the workspace
      if (selectedJobId === jobId) {
        setCurrentResult(null);
        setSelectedJobId(null);
      }
      await fetchJobs();
    } catch (err: any) {
      setError(err.message || "Failed to delete job.");
    } finally {
      setDeletingJobId(null);
    }
  };

  const formatSize = (bytes: number) => {
    if (bytes < 1024) return `${bytes} B`;
    const kb = bytes / 1024;
    if (kb < 1024) return `${kb.toFixed(1)} KB`;
    return `${(kb / 1024).toFixed(1)} MB`;
  };

  return (
    <div className={styles.container}>
      {/* Sidebar */}
      <aside className={styles.sidebar}>
        <div className={styles.brand}>
          <div className={styles.brandIcon}>🦉</div>
          <div>
            <h1>NightOwl</h1>
            <p>Scraper & Exporter</p>
          </div>
        </div>

        {/* Page Navigation Tabs */}
        <nav className={styles.navTabs}>
          <button
            type="button"
            className={`${styles.navTab} ${activeNav === "scrape" ? styles.activeNavTab : ""}`}
            onClick={() => setActiveNav("scrape")}
          >
            <span className={styles.navIcon}>🚀</span> Scrape
          </button>
          <button
            type="button"
            className={`${styles.navTab} ${activeNav === "history" ? styles.activeNavTab : ""}`}
            onClick={() => {
              setActiveNav("history");
              if (!selectedJobId && jobs.length > 0) {
                selectJob(jobs[0]);
              }
            }}
          >
            <span className={styles.navIcon}>📜</span> History
            {jobs.length > 0 && <span className={styles.navBadge}>{jobs.length}</span>}
          </button>
        </nav>

        {/* Page 1: Scrape Form */}
        {activeNav === "scrape" && (
          <form onSubmit={(e) => { setActiveNav("scrape"); handleScrape(e); }} className={styles.form}>
          <div className={styles.formGroup}>
            <label htmlFor="url">Target URL</label>
            <input
              id="url"
              type="url"
              placeholder="https://example.com"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              required
              disabled={isLoading}
            />
          </div>

          <div className={styles.formGroup}>
            <label>Export Formats</label>
            <div className={styles.formatGrid}>
              {["image", "pdf", "mhtml", "md"].map((fmt) => (
                <button
                  key={fmt}
                  type="button"
                  onClick={() => toggleFormat(fmt)}
                  className={`${styles.formatButton} ${
                    formats.includes(fmt) ? styles.activeFormat : ""
                  }`}
                  disabled={isLoading}
                >
                  <span className={styles.formatIndicator}></span>
                  {fmt.toUpperCase()}
                </button>
              ))}
            </div>
          </div>

          {/* Toggle Advanced */}
          <button
            type="button"
            onClick={() => setShowAdvanced(!showAdvanced)}
            className={styles.advancedToggle}
            disabled={isLoading}
          >
            {showAdvanced ? "Hide Advanced Settings ▲" : "Show Advanced Settings ▼"}
          </button>

          {showAdvanced && (
            <div className={styles.advancedSettings}>
              <div className={styles.formGroup}>
                <label className={styles.checkboxLabel}>
                  <input
                    type="checkbox"
                    checked={livePreview}
                    onChange={(e) => setLivePreview(e.target.checked)}
                    disabled={isLoading}
                  />
                  Live Browser Preview
                </label>
              </div>

              <div className={styles.formGroup}>
                <label className={styles.checkboxLabel}>
                  <input
                    type="checkbox"
                    checked={interactive}
                    onChange={(e) => setInteractive(e.target.checked)}
                    disabled={isLoading}
                  />
                  Interactive Mode (Manual Trigger)
                </label>
              </div>

              <div className={styles.formGroup}>
                <label className={styles.checkboxLabel}>
                  <input
                    type="checkbox"
                    checked={fullPage}
                    onChange={(e) => setFullPage(e.target.checked)}
                    disabled={isLoading}
                  />
                  Capture Full Height
                </label>
              </div>

              <div className={styles.formGroup}>
                <label className={styles.checkboxLabel}>
                  <input
                    type="checkbox"
                    checked={javascriptEnabled}
                    onChange={(e) => setJavascriptEnabled(e.target.checked)}
                    disabled={isLoading}
                  />
                  Enable JavaScript
                </label>
              </div>

              <div className={styles.row}>
                <div className={styles.formGroup}>
                  <label htmlFor="width">Width (px)</label>
                  <input
                    id="width"
                    type="number"
                    value={viewportWidth}
                    onChange={(e) => setViewportWidth(parseInt(e.target.value) || 1280)}
                    disabled={isLoading}
                  />
                </div>
                <div className={styles.formGroup}>
                  <label htmlFor="height">Height (px)</label>
                  <input
                    id="height"
                    type="number"
                    value={viewportHeight}
                    onChange={(e) => setViewportHeight(parseInt(e.target.value) || 800)}
                    disabled={isLoading}
                  />
                </div>
              </div>

              <div className={styles.formGroup}>
                <label htmlFor="waitUntil">Wait Until</label>
                <select
                  id="waitUntil"
                  value={waitUntil}
                  onChange={(e) => setWaitUntil(e.target.value)}
                  disabled={isLoading}
                >
                  <option value="load">On Load Event</option>
                  <option value="domcontentloaded">DOM Loaded</option>
                  <option value="networkidle">Network Idle (Recommended)</option>
                </select>
              </div>

              <div className={styles.formGroup}>
                <label htmlFor="extraWait">Extra Wait (ms)</label>
                <input
                  id="extraWait"
                  type="number"
                  placeholder="0"
                  value={extraWaitMs}
                  onChange={(e) => setExtraWaitMs(parseInt(e.target.value) || 0)}
                  disabled={isLoading}
                />
              </div>

              <div className={styles.formGroup}>
                <label htmlFor="timeout">Timeout (ms)</label>
                <input
                  id="timeout"
                  type="number"
                  placeholder="30000"
                  value={timeoutMs}
                  onChange={(e) => setTimeoutMs(parseInt(e.target.value) || 30000)}
                  disabled={isLoading}
                />
              </div>

              {formats.includes("image") && (
                <div className={styles.formGroup}>
                  <label htmlFor="imgFmt">Image Format</label>
                  <select
                    id="imgFmt"
                    value={imageFormat}
                    onChange={(e) => setImageFormat(e.target.value)}
                    disabled={isLoading}
                  >
                    <option value="png">PNG</option>
                    <option value="jpeg">JPEG</option>
                  </select>
                </div>
              )}

              {formats.includes("pdf") && (
                <div className={styles.row}>
                  <div className={styles.formGroup}>
                    <label htmlFor="pdfSize">PDF Size</label>
                    <select
                      id="pdfSize"
                      value={pageSize}
                      onChange={(e) => setPageSize(e.target.value)}
                      disabled={isLoading}
                    >
                      <option value="A4">A4</option>
                      <option value="Letter">Letter</option>
                      <option value="A3">A3</option>
                    </select>
                  </div>
                  <div className={styles.formGroup} style={{ alignSelf: "flex-end", paddingBottom: "10px" }}>
                    <label className={styles.checkboxLabel}>
                      <input
                        type="checkbox"
                        checked={pdfPrintBackground}
                        onChange={(e) => setPdfPrintBackground(e.target.checked)}
                        disabled={isLoading}
                      />
                      Print BG
                    </label>
                  </div>
                </div>
              )}

              <div className={styles.formGroup}>
                <label htmlFor="ua">Custom User-Agent</label>
                <input
                  id="ua"
                  type="text"
                  placeholder="Default Chrome User-Agent"
                  value={userAgent}
                  onChange={(e) => setUserAgent(e.target.value)}
                  disabled={isLoading}
                />
              </div>
            </div>
          )}

          <button type="submit" className={styles.submitButton} disabled={isLoading || !url}>
            {isLoading ? "Scraping..." : "Launch Scraper"}
          </button>
        </form>
        )}

        {/* Page 2: History List */}
        {activeNav === "history" && (
          <div className={styles.historySection}>
            <h2>Historical Runs</h2>
            <div className={styles.historyList}>
              {jobs.length === 0 ? (
                <p className={styles.emptyHistory}>No scraping runs found.</p>
              ) : (
                jobs.map((job) => (
                  <div
                    key={job.job_id}
                    onClick={() => selectJob(job)}
                    className={`${styles.historyCard} ${
                      selectedJobId === job.job_id ? styles.activeHistoryCard : ""
                    }`}
                  >
                    <div className={styles.historyCardHeader}>
                      <span className={styles.historyCardHost}>
                        {(() => { try { return new URL(job.url).hostname; } catch { return job.url; } })()}
                      </span>
                      <div className={styles.historyCardActions}>
                        <span className={styles.historyCardTime}>
                          {job.created_at
                            ? new Date(job.created_at * 1000).toLocaleTimeString([], {
                                hour: "2-digit",
                                minute: "2-digit",
                              })
                            : ""}
                        </span>
                        <button
                          className={styles.deleteJobBtn}
                          title="Delete job"
                          onClick={(e) => { e.stopPropagation(); handleDeleteJob(job.job_id); }}
                          disabled={deletingJobId === job.job_id}
                        >
                          {deletingJobId === job.job_id ? "⋯" : "✕"}
                        </button>
                      </div>
                    </div>
                    <div className={styles.historyCardTitle}>
                      {job.meta?.title || job.url}
                    </div>
                    <div className={styles.historyCardFormats}>
                      {job.exports.map((e) => (
                        <span key={e.format} className={styles.miniBadge}>
                          {e.format.toUpperCase()}
                        </span>
                      ))}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        )}
      </aside>

      {/* Main Workspace */}
      <main className={styles.mainContent}>
        {/* Loading Overlay — shown while scraping (non-interactive) */}
        {isLoading && !browserPanelActive && (
          <div className={styles.loadingOverlay}>
            <div className={styles.spinnerWrapper}>
              <div className={styles.glowRing}></div>
              <div className={styles.spinner}>🦉</div>
            </div>
            <h3>Scrape in progress...</h3>
            <p className={styles.loadingMessage}>{loadingStep}</p>
            <div style={{ display: "flex", gap: "10px", marginTop: "12px" }}>
              {interactive && (
                <button
                  type="button"
                  className={styles.triggerCaptureButton}
                  onClick={() => sendWS({ type: "capture" })}
                >
                  📸 Capture Page Now
                </button>
              )}
              <button
                type="button"
                className={styles.stopScrapeBtn}
                onClick={handleStopScrape}
              >
                🛑 Stop Scraping
              </button>
            </div>
          </div>
        )}

        {/* Live Interactive Browser Panel */}
        {browserPanelActive && (
          <div className={styles.browserPanel}>
            {/* URL Bar */}
            <div className={styles.browserUrlBar}>
              <span className={styles.browserDot} style={{background:"#ef4444"}}></span>
              <span className={styles.browserDot} style={{background:"#f59e0b"}}></span>
              <span className={styles.browserDot} style={{background:"#22c55e"}}></span>
              <input
                className={styles.browserUrlInput}
                value={navInputUrl || browserUrl}
                onChange={(e) => setNavInputUrl(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && handleNavNavigate()}
                placeholder="https://..."
                spellCheck={false}
              />
              <button className={styles.browserNavBtn} onClick={handleNavNavigate}>Go</button>
              <button
                className={styles.capturePanelBtn}
                onClick={() => sendWS({ type: "capture" })}
                title="Capture the current page state"
              >
                📸 Capture Now
              </button>
              <button
                className={styles.stopScrapeBtn}
                onClick={handleStopScrape}
                title="Stop scraping immediately without capturing"
              >
                🛑 Stop Scraping
              </button>
            </div>

            {/* Canvas — live browser rendering */}
            <div className={styles.browserCanvasWrap}>
              <canvas
                ref={canvasRef}
                className={styles.browserCanvas}
                width={liveBrowserSize.width}
                height={liveBrowserSize.height}
                tabIndex={0}
                onMouseMove={onCanvasMouseMove}
                onMouseDown={onCanvasMouseDown}
                onMouseUp={onCanvasMouseUp}
                onWheel={onCanvasWheel}
                onKeyDown={onCanvasKeyDown}
                onKeyUp={onCanvasKeyUp}
                onContextMenu={(e) => e.preventDefault()}
              />
              {isLoading && (
                <div className={styles.browserLoadingBadge}>
                  <span className={styles.browserSpinner}></span>
                  Scraping...
                </div>
              )}
            </div>
          </div>
        )}

        {/* Error message */}
        {error && (
          <div className={styles.errorBanner}>
            <h3>Scrape Job Failed</h3>
            <p>{error}</p>
          </div>
        )}

        {/* Display Current Scrape Details */}
        {currentResult ? (
          <div className={styles.workspaceGrid}>
            {/* Top overview panel */}
            <section className={styles.overviewPanel}>
              <div className={styles.overviewMain}>
                <div className={styles.overviewHeaderRow}>
                  <span className={styles.badgeSuccess}>SUCCESSFULLY SCRAPED</span>
                </div>
                <h1>{currentResult.meta?.title || "Scraped Document"}</h1>
                <a
                  href={currentResult.url}
                  target="_blank"
                  rel="noreferrer"
                  className={styles.targetLink}
                >
                  {currentResult.url} ↗
                </a>
                {currentResult.meta?.description && (
                  <p className={styles.metaDescription}>{currentResult.meta.description}</p>
                )}
              </div>

              <div className={styles.overviewRight}>
                <button
                  className={styles.workspaceDeleteBtn}
                  onClick={() => handleDeleteJob(currentResult.job_id)}
                  disabled={!!deletingJobId}
                  title="Delete this scrape job"
                >
                  {deletingJobId === currentResult.job_id ? "⋯ Deleting..." : "✕ Delete Scrape"}
                </button>

                <div className={styles.quickStats}>
                  <div className={styles.statBox}>
                    <div className={styles.statNum}>{currentResult.meta?.num_links ?? 0}</div>
                    <div className={styles.statLabel}>Links Found</div>
                  </div>
                  <div className={styles.statBox}>
                    <div className={styles.statNum}>{currentResult.meta?.num_images ?? 0}</div>
                    <div className={styles.statLabel}>Images Found</div>
                  </div>
                  <div className={styles.statBox}>
                    <div className={styles.statNum}>
                      {currentResult.meta?.language ? currentResult.meta.language.toUpperCase() : "N/A"}
                    </div>
                    <div className={styles.statLabel}>Language</div>
                  </div>
                </div>
              </div>
            </section>

            {/* Layout divided into Previews (Left) and Available Exports (Right) */}
            <div className={styles.layoutColumns}>
              {/* Previews Tabs */}
              <section className={styles.previewSection}>
                <div className={styles.tabHeader}>
                  {getImageExport(currentResult.exports) && (
                    <button
                      className={`${styles.tabButton} ${
                        activePreviewTab === "visual" ? styles.activeTab : ""
                      }`}
                      onClick={() => setActivePreviewTab("visual")}
                    >
                      Visual Screenshot
                    </button>
                  )}
                  {getMarkdownExport(currentResult.exports) && (
                    <button
                      className={`${styles.tabButton} ${
                        activePreviewTab === "markdown" ? styles.activeTab : ""
                      }`}
                      onClick={() => setActivePreviewTab("markdown")}
                    >
                      Markdown Preview
                    </button>
                  )}
                  {getPDFExport(currentResult.exports) && (
                    <button
                      className={`${styles.tabButton} ${
                        activePreviewTab === "pdf" ? styles.activeTab : ""
                      }`}
                      onClick={() => setActivePreviewTab("pdf")}
                    >
                      PDF Preview
                    </button>
                  )}
                  {getMHTMLExport(currentResult.exports) && (
                    <button
                      className={`${styles.tabButton} ${
                        activePreviewTab === "mhtml" ? styles.activeTab : ""
                      }`}
                      onClick={() => setActivePreviewTab("mhtml")}
                    >
                      MHTML Preview
                    </button>
                  )}
                  <button
                    className={`${styles.tabButton} ${
                      activePreviewTab === "metadata" ? styles.activeTab : ""
                    }`}
                    onClick={() => setActivePreviewTab("metadata")}
                  >
                    Raw Document Metadata
                  </button>
                </div>

                <div className={styles.tabContent}>
                  {activePreviewTab === "visual" && getImageExport(currentResult.exports) && (
                    <div className={styles.visualWrapper}>
                      {/* eslint-disable-next-line @next/next/no-img-element */}
                      <img
                        src={`${BACKEND_URL}${getImageExport(currentResult.exports)!.url}`}
                        alt="Scraped screenshot viewport"
                        className={styles.screenshotImage}
                      />
                    </div>
                  )}

                  {activePreviewTab === "markdown" && getMarkdownExport(currentResult.exports) && (
                    <div className={styles.markdownWrapper}>
                      {isLoadingMarkdown ? (
                        <p className={styles.loadingText}>Fetching Markdown content...</p>
                      ) : (
                        <pre className={styles.markdownCode}>
                          <code>{markdownContent}</code>
                        </pre>
                      )}
                    </div>
                  )}

                  {activePreviewTab === "pdf" && getPDFExport(currentResult.exports) && (
                    <div className={styles.iframeWrapper}>
                      <iframe
                        src={`${BACKEND_URL}${getPDFExport(currentResult.exports)!.url}`}
                        title="PDF Deliverable Preview"
                        className={styles.previewIframe}
                      />
                    </div>
                  )}

                  {activePreviewTab === "mhtml" && getMHTMLExport(currentResult.exports) && (
                    <div className={styles.iframeWrapper}>
                      <iframe
                        src={`${BACKEND_URL}/api/jobs/${currentResult.job_id}/mhtml-preview`}
                        title="MHTML Archive Preview"
                        className={styles.previewIframe}
                      />
                    </div>
                  )}

                  {activePreviewTab === "metadata" && (
                    <div className={styles.metadataWrapper}>
                      <table className={styles.metaTable}>
                        <tbody>
                          <tr>
                            <th>Document Title</th>
                            <td>{currentResult.meta?.title || "No title extracted"}</td>
                          </tr>
                          <tr>
                            <th>Description Meta</th>
                            <td>{currentResult.meta?.description || "No description extracted"}</td>
                          </tr>
                          <tr>
                            <th>Canonical Link</th>
                            <td>
                              <a href={currentResult.meta?.canonical_url} target="_blank" rel="noreferrer">
                                {currentResult.meta?.canonical_url || currentResult.url}
                              </a>
                            </td>
                          </tr>
                          <tr>
                            <th>Detected Language</th>
                            <td>{currentResult.meta?.language || "Unknown"}</td>
                          </tr>
                          <tr>
                            <th>Achor Link Tags</th>
                            <td>{currentResult.meta?.num_links ?? 0} links inside DOM</td>
                          </tr>
                          <tr>
                            <th>Image Asset Tags</th>
                            <td>{currentResult.meta?.num_images ?? 0} images in source HTML</td>
                          </tr>
                          <tr>
                            <th>Internal Job Identifier</th>
                            <td><code>{currentResult.job_id}</code></td>
                          </tr>
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </section>

              {/* Exports panel */}
              <section className={styles.exportsSection}>
                <h2>Exported Deliverables</h2>
                <div className={styles.exportsList}>
                  {currentResult.exports.map((exp) => (
                    <div key={exp.format} className={styles.exportCard}>
                      <div className={styles.exportCardMain}>
                        <div className={styles.exportIcon}>
                          {exp.format === "image" && "🖼️"}
                          {exp.format === "pdf" && "📕"}
                          {exp.format === "mhtml" && "📦"}
                          {exp.format === "md" && "📝"}
                        </div>
                        <div>
                          <h3>{exp.format.toUpperCase()} Deliverable</h3>
                          <p>{formatSize(exp.size_bytes)}</p>
                        </div>
                      </div>
                      <a
                        href={`${BACKEND_URL}${exp.url}`}
                        target="_blank"
                        rel="noreferrer"
                        download
                        className={styles.downloadButton}
                      >
                        Download
                      </a>
                    </div>
                  ))}
                </div>
              </section>
            </div>
          </div>
        ) : (
          /* Welcome Panel when no result is loaded */
          <div className={styles.welcomePanel}>
            <div className={styles.welcomeIcon}>🦉</div>
            <h2>NightOwl Scraper Engine</h2>
            <p>
              Enter a URL on the left panel to crawl and capture web pages using headless Chromium. 
              You can export files as full screenshots, PDFs, MHTML archives, or clean Markdown files.
            </p>
            <div className={styles.features}>
              <div className={styles.featureItem}>
                <h3>⚡ High Fidelity</h3>
                <p>Fully executes JS before capturing pages</p>
              </div>
              <div className={styles.featureItem}>
                <h3>🛡️ Customizable</h3>
                <p>Configure timeouts, size viewports, and custom User-Agents</p>
              </div>
              <div className={styles.featureItem}>
                <h3>📁 Local Storage</h3>
                <p>All scrapes are stored locally inside the project folder</p>
              </div>
            </div>
          </div>
        )}
      </main>
    </div>
  );
}
