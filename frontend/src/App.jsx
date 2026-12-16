import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  AlertTriangle,
  ArrowDownToLine,
  CheckCircle2,
  ClipboardPaste,
  Clock,
  Globe,
  History,
  Link2,
  Loader2,
  Music,
  ShieldCheck,
  Sparkles,
  X,
} from "lucide-react";
import { MediaSkeleton } from "./components/MediaSkeleton";
import { ModeToggle } from "./components/ModeToggle";
import { FormatSelector } from "./components/FormatSelector";

const SUPPORTED_PLATFORMS = [
  "YouTube",
  "Instagram",
  "X / Twitter",
  "TikTok",
  "Reddit",
  "Vimeo",
  "SoundCloud",
];

const RECENT_STORAGE_KEY = "velofetch_recent_v1";

function loadRecentLinks() {
  try {
    const raw = localStorage.getItem(RECENT_STORAGE_KEY);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.slice(0, 5) : [];
  } catch {
    return [];
  }
}

function createJobId() {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `job-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

export default function App() {
  const [urlInput, setUrlInput] = useState("");
  const [loadingInfo, setLoadingInfo] = useState(false);
  const [errorMsg, setErrorMsg] = useState(null);
  const [clipboardHint, setClipboardHint] = useState(null);
  const [mediaInfo, setMediaInfo] = useState(null);
  const [thumbFailed, setThumbFailed] = useState(false);
  const [recentLinks, setRecentLinks] = useState(() => loadRecentLinks());

  // Format selection state
  const [mode, setMode] = useState("video");
  const [videoContainer, setVideoContainer] = useState("mp4");
  const [videoQuality, setVideoQuality] = useState("720p");
  const [audioFormat, setAudioFormat] = useState("mp3");
  const [audioBitrate, setAudioBitrate] = useState("320kbps");

  // Download progress state
  const [downloadState, setDownloadState] = useState({
    active: false,
    stage: "idle", // idle | extracting | downloading | processing | streaming | done | error
    percent: null,
    message: "",
    downloadUrl: null,
  });

  const eventSourceRef = useRef(null);
  const iframeRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    return () => {
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
      }
    };
  }, []);

  function closeProgressStream() {
    if (eventSourceRef.current) {
      eventSourceRef.current.close();
      eventSourceRef.current = null;
    }
  }

  async function fetchMetadata(targetUrl) {
    const trimmed = (targetUrl ?? urlInput).trim();
    if (!trimmed) {
      setErrorMsg("Please paste or enter a valid public media URL.");
      return;
    }

    closeProgressStream();
    setDownloadState({
      active: false,
      stage: "idle",
      percent: null,
      message: "",
      downloadUrl: null,
    });
    setErrorMsg(null);
    setClipboardHint(null);
    setMediaInfo(null);
    setThumbFailed(false);
    setLoadingInfo(true);

    try {
      const resp = await fetch("/api/info", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: trimmed }),
      });
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        setErrorMsg(
          data.detail || "Unable to inspect this link. Please check the URL and try again."
        );
        return;
      }

      setMediaInfo(data);
      const nextRecent = [
        {
          url: trimmed,
          title: data.title,
          source_domain: data.source_domain,
          duration_text: data.duration_text,
        },
        ...recentLinks.filter((item) => item.url !== trimmed),
      ].slice(0, 5);
      setRecentLinks(nextRecent);
      try {
        localStorage.setItem(RECENT_STORAGE_KEY, JSON.stringify(nextRecent));
      } catch {
        // Ignore storage quota issues
      }

      const resolutions = data?.video_options?.resolutions || [];
      if (data.is_audio_only_source || resolutions.length === 0) {
        setMode("audio");
      } else {
        setMode("video");
        const preferred =
          resolutions.find((r) => r.quality === "1080p") ||
          resolutions.find((r) => r.quality === "720p") ||
          resolutions[0];
        if (preferred) {
          setVideoQuality(preferred.quality);
        }
      }
    } catch {
      setErrorMsg("Network error while contacting the server. Please try again.");
    } finally {
      setLoadingInfo(false);
    }
  }

  async function handlePaste() {
    setClipboardHint(null);
    setErrorMsg(null);
    if (!navigator.clipboard || typeof navigator.clipboard.readText !== "function") {
      setClipboardHint("Clipboard paste is unavailable in this browser. Long-press the input to paste.");
      inputRef.current?.focus();
      return;
    }

    try {
      const text = (await navigator.clipboard.readText()).trim();
      if (!text) {
        setClipboardHint("Your clipboard is empty.");
        return;
      }
      setUrlInput(text);
      if (/^https?:\/\//i.test(text)) {
        fetchMetadata(text);
      }
    } catch {
      setClipboardHint("Clipboard permission denied. Tap the input field to paste manually.");
      inputRef.current?.focus();
    }
  }

  function handleClear() {
    closeProgressStream();
    setUrlInput("");
    setErrorMsg(null);
    setClipboardHint(null);
    setMediaInfo(null);
    setDownloadState({
      active: false,
      stage: "idle",
      percent: null,
      message: "",
      downloadUrl: null,
    });
    inputRef.current?.focus();
  }

  function handleClearHistory() {
    setRecentLinks([]);
    try {
      localStorage.removeItem(RECENT_STORAGE_KEY);
    } catch {
      // Ignore storage issues
    }
  }

  function handleFormSubmit(e) {
    e.preventDefault();
    fetchMetadata(urlInput);
  }

  function handleStartDownload() {
    if (!mediaInfo || downloadState.active) return;

    const trimmedUrl = urlInput.trim();
    const selectedFormat = mode === "video" ? videoContainer : audioFormat;
    const selectedQuality = mode === "video" ? videoQuality : audioBitrate;
    const jobId = createJobId();

    const params = new URLSearchParams({
      url: trimmedUrl,
      mode,
      format: selectedFormat,
      quality: selectedQuality,
      job_id: jobId,
    });
    const downloadUrl = `/api/download?${params.toString()}`;

    closeProgressStream();
    setErrorMsg(null);
    setDownloadState({
      active: true,
      stage: "extracting",
      percent: null,
      message: "Preparing stream...",
      downloadUrl,
    });

    const es = new EventSource(`/api/progress/${encodeURIComponent(jobId)}`);
    eventSourceRef.current = es;

    es.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        if (payload.stage === "connected") return;

        if (payload.stage === "error") {
          setErrorMsg(
            payload.error || payload.message || "Download failed. Please try another format."
          );
          setDownloadState({
            active: false,
            stage: "error",
            percent: null,
            message: "",
            downloadUrl: null,
          });
          es.close();
          eventSourceRef.current = null;
          return;
        }

        if (payload.stage === "done") {
          setDownloadState({
            active: false,
            stage: "done",
            percent: 100,
            message: payload.message || "Download started!",
            downloadUrl,
          });
          es.close();
          eventSourceRef.current = null;
          return;
        }

        setDownloadState((prev) => ({
          ...prev,
          active: true,
          stage: payload.stage || prev.stage,
          percent: typeof payload.percent === "number" ? payload.percent : prev.percent,
          message: payload.message || prev.message,
        }));
      } catch {
        // Ignore malformed heartbeat
      }
    };

    es.onerror = () => {
      // Leave download running if browser handles native transfer; stop spinner if stalled
      es.close();
      eventSourceRef.current = null;
      setDownloadState((prev) => {
        if (!prev.active) return prev;
        return {
          ...prev,
          active: false,
          stage: prev.stage === "streaming" ? "done" : prev.stage,
        };
      });
    };

    // Trigger native browser download (Content-Disposition: attachment) without navigating away
    if (iframeRef.current) {
      iframeRef.current.src = downloadUrl;
    }
  }

  return (
    <div className="relative min-h-screen w-full bg-[#08090d] text-zinc-100 overflow-x-hidden">
      {/* Subtle ambient background glows */}
      <div className="pointer-events-none fixed inset-0 overflow-hidden">
        <div className="absolute -top-32 left-1/2 -translate-x-1/2 w-[540px] h-[360px] rounded-full bg-indigo-600/[0.14] blur-[110px]" />
        <div className="absolute bottom-0 right-0 w-[340px] h-[300px] rounded-full bg-violet-600/[0.08] blur-[110px]" />
      </div>

      {/* Hidden iframe to initiate native Content-Disposition: attachment downloads */}
      <iframe
        ref={iframeRef}
        title="Media download frame"
        className="hidden"
        aria-hidden="true"
      />

      <main className="relative z-10 w-full max-w-lg mx-auto px-4 pt-6 pb-16 sm:pt-10 space-y-5">
        {/* Header */}
        <header className="space-y-2.5 text-center">
          <div className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-white/[0.05] border border-white/[0.08] text-xs font-medium text-indigo-300">
            <Sparkles className="w-3.5 h-3.5" />
            <span>Universal Public Media Downloader</span>
          </div>
          <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-white">
            Save any public video or audio
          </h1>
          <p className="text-sm text-zinc-400 max-w-sm mx-auto leading-relaxed">
            Paste a public link from YouTube, Instagram, X, TikTok, Reddit, Vimeo, or SoundCloud.
          </p>
        </header>

        {/* Step 1: URL Input Card */}
        <section className="rounded-3xl bg-white/[0.04] border border-white/[0.08] p-3.5 sm:p-4 backdrop-blur-xl shadow-2xl space-y-3">
          <form onSubmit={handleFormSubmit} className="space-y-3">
            <div className="relative flex items-center rounded-2xl bg-black/50 border border-white/[0.1] focus-within:border-indigo-400/60 focus-within:ring-2 focus-within:ring-indigo-500/20 transition-all min-h-[52px]">
              <Link2 className="w-4 h-4 text-zinc-500 ml-3.5 shrink-0" />
              <input
                ref={inputRef}
                type="url"
                inputMode="url"
                autoComplete="off"
                autoCorrect="off"
                spellCheck="false"
                value={urlInput}
                onChange={(e) => {
                  setUrlInput(e.target.value);
                  if (errorMsg) setErrorMsg(null);
                }}
                placeholder="https://youtube.com/watch?v=..."
                aria-label="Public media URL"
                className="w-full min-w-0 bg-transparent px-3 py-3.5 text-sm text-white placeholder:text-zinc-500 focus:outline-none"
              />
              {urlInput && (
                <motion.button
                  type="button"
                  whileTap={{ scale: 0.9 }}
                  onClick={handleClear}
                  aria-label="Clear URL"
                  className="flex items-center justify-center min-w-[44px] min-h-[48px] text-zinc-400 hover:text-white transition-colors shrink-0"
                >
                  <X className="w-4 h-4" />
                </motion.button>
              )}
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <motion.button
                type="button"
                whileTap={{ scale: 0.97 }}
                onClick={handlePaste}
                className="flex items-center justify-center gap-2 min-h-[48px] px-4 rounded-2xl bg-white/[0.06] hover:bg-white/[0.1] border border-white/[0.09] text-sm font-medium text-zinc-200 transition-colors"
              >
                <ClipboardPaste className="w-4 h-4 text-indigo-300 shrink-0" />
                <span>Paste</span>
              </motion.button>

              <motion.button
                type="submit"
                whileTap={{ scale: 0.97 }}
                disabled={loadingInfo || !urlInput.trim()}
                className="flex items-center justify-center gap-2 min-h-[48px] px-4 rounded-2xl bg-indigo-500 hover:bg-indigo-400 disabled:bg-indigo-500/35 disabled:text-white/50 text-sm font-semibold text-white shadow-lg shadow-indigo-500/20 transition-colors"
              >
                {loadingInfo ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin shrink-0" />
                    <span>Fetching...</span>
                  </>
                ) : (
                  <span>Get Media</span>
                )}
              </motion.button>
            </div>
          </form>

          {clipboardHint && (
            <p className="text-xs text-zinc-400 px-1">{clipboardHint}</p>
          )}

          {/* Platform badges */}
          <div className="flex flex-wrap items-center justify-center gap-1.5 pt-1">
            {SUPPORTED_PLATFORMS.map((platform) => (
              <span
                key={platform}
                className="px-2 py-0.5 rounded-full bg-white/[0.03] border border-white/[0.06] text-[11px] text-zinc-400"
              >
                {platform}
              </span>
            ))}
          </div>
        </section>

        {/* Error Banner */}
        <AnimatePresence mode="wait">
          {errorMsg && (
            <motion.div
              key="error-banner"
              role="alert"
              initial={{ opacity: 0, y: -8, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              exit={{ opacity: 0, y: -6, scale: 0.98 }}
              transition={{ duration: 0.2 }}
              className="flex items-start gap-3 rounded-2xl bg-rose-500/12 border border-rose-400/30 p-3.5 text-sm text-rose-200 backdrop-blur-md"
            >
              <AlertTriangle className="w-5 h-5 text-rose-400 shrink-0 mt-0.5" />
              <div className="min-w-0 flex-1 space-y-1">
                <p className="font-medium leading-snug break-words">{errorMsg}</p>
              </div>
              <button
                type="button"
                onClick={() => setErrorMsg(null)}
                aria-label="Dismiss error"
                className="p-1 text-rose-300/70 hover:text-rose-200 shrink-0"
              >
                <X className="w-4 h-4" />
              </button>
            </motion.div>
          )}
        </AnimatePresence>

        {/* Step 2-5: Skeleton Loader or Media Preview + Format Controls + Download */}
        <AnimatePresence mode="wait">
          {!loadingInfo && !mediaInfo && recentLinks.length > 0 && (
            <motion.section
              key="recent-links"
              initial={{ opacity: 0, y: 6 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -4 }}
              transition={{ duration: 0.2 }}
              className="rounded-3xl bg-white/[0.03] border border-white/[0.07] p-3.5 space-y-2.5 backdrop-blur-xl"
            >
              <div className="flex items-center justify-between px-0.5">
                <span className="inline-flex items-center gap-1.5 text-xs font-medium text-zinc-400">
                  <History className="w-3.5 h-3.5 text-indigo-300" />
                  Recent Public Links
                </span>
                <button
                  type="button"
                  onClick={handleClearHistory}
                  className="text-[11px] text-zinc-500 hover:text-zinc-300 transition-colors px-1.5 py-0.5"
                >
                  Clear
                </button>
              </div>
              <div className="space-y-1.5">
                {recentLinks.map((item) => (
                  <button
                    key={item.url}
                    type="button"
                    onClick={() => {
                      setUrlInput(item.url);
                      fetchMetadata(item.url);
                    }}
                    className="w-full flex items-center justify-between gap-2.5 min-h-[46px] px-3 py-2 rounded-2xl bg-black/35 hover:bg-white/[0.06] border border-white/[0.06] text-left transition-colors"
                  >
                    <div className="min-w-0 flex-1">
                      <p className="text-xs font-medium text-zinc-200 truncate">
                        {item.title}
                      </p>
                      <p className="text-[11px] text-zinc-500 truncate">
                        {item.source_domain}
                      </p>
                    </div>
                    {item.duration_text && (
                      <span className="text-[11px] font-mono text-zinc-400 tabular-nums shrink-0">
                        {item.duration_text}
                      </span>
                    )}
                  </button>
                ))}
              </div>
            </motion.section>
          )}

          {loadingInfo && <MediaSkeleton key="skeleton" />}

          {!loadingInfo && mediaInfo && (
            <motion.section
              key="media-card"
              initial={{ opacity: 0, y: 14 }}
              animate={{ opacity: 1, y: 0 }}
              exit={{ opacity: 0, y: -8 }}
              transition={{ duration: 0.26, ease: [0.22, 1, 0.36, 1] }}
              className="rounded-3xl bg-white/[0.04] border border-white/[0.08] p-4 space-y-4 backdrop-blur-xl shadow-2xl"
            >
              {/* Thumbnail + Domain + Duration */}
              <div className="relative w-full aspect-video rounded-2xl overflow-hidden bg-black/60 border border-white/[0.06]">
                {mediaInfo.thumbnail && !thumbFailed ? (
                  <img
                    src={mediaInfo.thumbnail}
                    alt={mediaInfo.title}
                    referrerPolicy="no-referrer"
                    onError={() => setThumbFailed(true)}
                    className="w-full h-full object-cover"
                  />
                ) : (
                  <div className="w-full h-full flex flex-col items-center justify-center gap-2 text-zinc-500">
                    <Music className="w-10 h-10" />
                    <span className="text-xs">Preview unavailable</span>
                  </div>
                )}

                <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/70 via-transparent to-black/20" />

                <div className="absolute bottom-2.5 left-2.5 right-2.5 flex items-center justify-between gap-2">
                  <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-black/70 backdrop-blur-md border border-white/10 text-xs font-medium text-zinc-200 max-w-[65%] truncate">
                    <Globe className="w-3 h-3 text-indigo-300 shrink-0" />
                    <span className="truncate">{mediaInfo.source_domain}</span>
                  </span>

                  {mediaInfo.duration_text && (
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-black/75 backdrop-blur-md border border-white/10 text-xs font-mono font-medium text-white tabular-nums shrink-0">
                      <Clock className="w-3 h-3 text-zinc-300" />
                      {mediaInfo.duration_text}
                    </span>
                  )}
                </div>
              </div>

              {/* Title */}
              <div className="px-0.5">
                <h2 className="text-base sm:text-lg font-semibold text-white leading-snug line-clamp-2 break-words">
                  {mediaInfo.title}
                </h2>
              </div>

              {/* Step 3: Mode Toggle */}
              <ModeToggle
                mode={mode}
                onChange={setMode}
                disableVideo={
                  mediaInfo.is_audio_only_source ||
                  (mediaInfo.video_options?.resolutions || []).length === 0
                }
              />

              {/* Step 4: Format & Quality Selector */}
              <AnimatePresence mode="wait">
                <FormatSelector
                  mode={mode}
                  mediaInfo={mediaInfo}
                  videoContainer={videoContainer}
                  onVideoContainerChange={setVideoContainer}
                  videoQuality={videoQuality}
                  onVideoQualityChange={setVideoQuality}
                  audioFormat={audioFormat}
                  onAudioFormatChange={setAudioFormat}
                  audioBitrate={audioBitrate}
                  onAudioBitrateChange={setAudioBitrate}
                />
              </AnimatePresence>

              {/* Step 5: Direct-to-Device Download CTA & Real-Time Progress */}
              <div className="space-y-3 pt-1">
                <motion.button
                  type="button"
                  whileTap={{ scale: 0.98 }}
                  disabled={downloadState.active}
                  onClick={handleStartDownload}
                  className="w-full flex items-center justify-center gap-2.5 min-h-[54px] px-5 rounded-2xl bg-gradient-to-r from-indigo-500 to-violet-500 hover:from-indigo-400 hover:to-violet-400 disabled:opacity-60 text-base font-semibold text-white shadow-xl shadow-indigo-500/25 transition-all"
                >
                  {downloadState.active ? (
                    <>
                      <Loader2 className="w-5 h-5 animate-spin shrink-0" />
                      <span>Preparing Download...</span>
                    </>
                  ) : (
                    <>
                      <ArrowDownToLine className="w-5 h-5 shrink-0" />
                      <span>
                        Download{" "}
                        {mode === "video"
                          ? `${videoQuality} ${videoContainer.toUpperCase()}`
                          : `${audioFormat.toUpperCase()} · ${
                              audioFormat === "wav" ? "PCM" : audioBitrate
                            }`}
                      </span>
                    </>
                  )}
                </motion.button>

                <AnimatePresence>
                  {(downloadState.active || downloadState.stage === "done") && (
                    <motion.div
                      initial={{ opacity: 0, height: 0 }}
                      animate={{ opacity: 1, height: "auto" }}
                      exit={{ opacity: 0, height: 0 }}
                      className="overflow-hidden rounded-2xl bg-black/40 border border-white/[0.08] p-3 space-y-2"
                    >
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="flex items-center gap-1.5 text-zinc-200 font-medium truncate">
                          {downloadState.stage === "done" ? (
                            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
                          ) : (
                            <Loader2 className="w-3.5 h-3.5 text-indigo-400 animate-spin shrink-0" />
                          )}
                          <span className="truncate">{downloadState.message}</span>
                        </span>
                        {typeof downloadState.percent === "number" && (
                          <span className="font-mono text-indigo-300 tabular-nums shrink-0">
                            {Math.round(downloadState.percent)}%
                          </span>
                        )}
                      </div>

                      <div className="relative h-2 w-full rounded-full bg-white/[0.08] overflow-hidden">
                        {typeof downloadState.percent === "number" ? (
                          <motion.div
                            className={`h-full rounded-full ${
                              downloadState.stage === "done"
                                ? "bg-emerald-400"
                                : "bg-gradient-to-r from-indigo-400 to-violet-400"
                            }`}
                            initial={{ width: 0 }}
                            animate={{ width: `${downloadState.percent}%` }}
                            transition={{ ease: "easeOut", duration: 0.25 }}
                          />
                        ) : (
                          <div className="h-full w-2/5 rounded-full bg-gradient-to-r from-indigo-400 to-violet-400 animate-indeterminate" />
                        )}
                      </div>

                      {downloadState.stage === "done" && downloadState.downloadUrl && (
                        <div className="text-right">
                          <a
                            href={downloadState.downloadUrl}
                            className="text-[11px] text-indigo-300 hover:text-indigo-200 underline underline-offset-2"
                          >
                            Tap here if download didn&apos;t start
                          </a>
                        </div>
                      )}
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            </motion.section>
          )}
        </AnimatePresence>

        {/* Footer */}
        <footer className="flex items-center justify-center gap-2 text-xs text-zinc-500 pt-2">
          <ShieldCheck className="w-3.5 h-3.5 text-zinc-500 shrink-0" />
          <span>Public links only · No logins, cookies, or DRM bypass</span>
        </footer>
      </main>
    </div>
  );
}
