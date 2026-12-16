import { motion } from "framer-motion";
import { Check, Sparkles, Zap } from "lucide-react";

function resolutionBadge(height) {
  if (height >= 2160) return "4K UHD";
  if (height >= 1440) return "2K QHD";
  if (height >= 1080) return "Full HD";
  if (height >= 720) return "HD";
  return "SD";
}

export function FormatSelector({
  mode,
  mediaInfo,
  videoContainer,
  onVideoContainerChange,
  videoQuality,
  onVideoQualityChange,
  audioFormat,
  onAudioFormatChange,
  audioBitrate,
  onAudioBitrateChange,
}) {
  if (mode === "video") {
    const containers = mediaInfo?.video_options?.containers || ["mp4", "webm"];
    const resolutions = mediaInfo?.video_options?.resolutions || [];

    return (
      <motion.div
        key="video-options"
        initial={{ opacity: 0, y: 6 }}
        animate={{ opacity: 1, y: 0 }}
        exit={{ opacity: 0, y: -6 }}
        transition={{ duration: 0.18 }}
        className="space-y-4"
      >
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs font-medium text-zinc-400 px-0.5">
            <span>Container Format</span>
            <span className="text-zinc-500">Video + Audio</span>
          </div>
          <div className="grid grid-cols-2 gap-2">
            {containers.map((c) => {
              const active = videoContainer === c;
              return (
                <motion.button
                  key={c}
                  type="button"
                  whileTap={{ scale: 0.97 }}
                  onClick={() => onVideoContainerChange(c)}
                  className={`flex items-center justify-center gap-2 min-h-[46px] rounded-xl border text-sm font-semibold uppercase tracking-wide transition-colors ${
                    active
                      ? "bg-indigo-500/20 border-indigo-400/50 text-indigo-200 shadow-inner"
                      : "bg-white/[0.03] border-white/[0.08] text-zinc-300 hover:bg-white/[0.06]"
                  }`}
                >
                  {active && <Check className="w-4 h-4 text-indigo-300 shrink-0" />}
                  <span>{c.toUpperCase()}</span>
                </motion.button>
              );
            })}
          </div>
        </div>

        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs font-medium text-zinc-400 px-0.5">
            <span>Resolution</span>
            <span className="text-zinc-500">Est. Size</span>
          </div>
          <div className="grid grid-cols-2 gap-2.5">
            {resolutions.map((res) => {
              const active = videoQuality === res.quality;
              const fmtDetails = res.formats?.[videoContainer] || {};
              const sizeLabel = fmtDetails.size_label || "Size varies";
              const isDirect = Boolean(fmtDetails.direct);

              return (
                <motion.button
                  key={res.quality}
                  type="button"
                  whileTap={{ scale: 0.97 }}
                  onClick={() => onVideoQualityChange(res.quality)}
                  className={`flex flex-col justify-between min-h-[64px] p-3 rounded-2xl border text-left transition-colors ${
                    active
                      ? "bg-indigo-500/18 border-indigo-400/55 text-white shadow-lg shadow-indigo-500/10"
                      : "bg-white/[0.03] border-white/[0.08] text-zinc-300 hover:bg-white/[0.06]"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1.5 w-full">
                    <span className="text-sm font-semibold tabular-nums">
                      {res.quality}
                    </span>
                    <span
                      className={`text-[10px] font-medium px-1.5 py-0.5 rounded-md ${
                        active
                          ? "bg-indigo-400/25 text-indigo-200"
                          : "bg-white/[0.06] text-zinc-400"
                      }`}
                    >
                      {resolutionBadge(res.height)}
                    </span>
                  </div>
                  <div className="flex items-center justify-between gap-1.5 w-full mt-1.5">
                    <span className="text-xs font-mono text-zinc-400 truncate">
                      {sizeLabel}
                    </span>
                    {isDirect && (
                      <span
                        title="Streams directly without server transcoding"
                        className="inline-flex items-center gap-0.5 text-[10px] text-emerald-300/90"
                      >
                        <Zap className="w-2.5 h-2.5" />
                        Fast
                      </span>
                    )}
                  </div>
                </motion.button>
              );
            })}
          </div>
        </div>
      </motion.div>
    );
  }

  const audioFormats = mediaInfo?.audio_options?.formats || ["mp3", "m4a", "wav", "opus"];
  const bitrates = mediaInfo?.audio_options?.bitrates || ["320kbps", "192kbps", "128kbps"];
  const estimates = mediaInfo?.audio_options?.estimates || {};

  return (
    <motion.div
      key="audio-options"
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -6 }}
      transition={{ duration: 0.18 }}
      className="space-y-4"
    >
      <div className="space-y-2">
        <div className="flex items-center justify-between text-xs font-medium text-zinc-400 px-0.5">
          <span>Audio Format</span>
          <span className="text-zinc-500">FFmpeg Extracted</span>
        </div>
        <div className="grid grid-cols-4 gap-2">
          {audioFormats.map((fmt) => {
            const active = audioFormat === fmt;
            return (
              <motion.button
                key={fmt}
                type="button"
                whileTap={{ scale: 0.96 }}
                onClick={() => onAudioFormatChange(fmt)}
                className={`flex items-center justify-center min-h-[46px] rounded-xl border text-xs sm:text-sm font-semibold uppercase tracking-wide transition-colors ${
                  active
                    ? "bg-indigo-500/20 border-indigo-400/50 text-indigo-200"
                    : "bg-white/[0.03] border-white/[0.08] text-zinc-300 hover:bg-white/[0.06]"
                }`}
              >
                {fmt.toUpperCase()}
              </motion.button>
            );
          })}
        </div>
      </div>

      <div className="space-y-2">
        <div className="flex items-center justify-between text-xs font-medium text-zinc-400 px-0.5">
          <span>{audioFormat === "wav" ? "Quality (Lossless PCM)" : "Audio Bitrate"}</span>
          <span className="text-zinc-500">Est. Size</span>
        </div>
        <div className="grid grid-cols-3 gap-2">
          {bitrates.map((br) => {
            const active = audioBitrate === br;
            const estLabel = estimates?.[audioFormat]?.[br]?.size_label || "Size varies";
            return (
              <motion.button
                key={br}
                type="button"
                whileTap={{ scale: 0.97 }}
                onClick={() => onAudioBitrateChange(br)}
                className={`flex flex-col justify-between min-h-[60px] p-2.5 rounded-2xl border text-left transition-colors ${
                  active
                    ? "bg-indigo-500/18 border-indigo-400/55 text-white"
                    : "bg-white/[0.03] border-white/[0.08] text-zinc-300 hover:bg-white/[0.06]"
                }`}
              >
                <div className="flex items-center justify-between gap-1 w-full">
                  <span className="text-xs sm:text-sm font-semibold tabular-nums">
                    {audioFormat === "wav" ? "PCM" : br}
                  </span>
                  {br === "320kbps" && (
                    <Sparkles className="w-3 h-3 text-indigo-300 shrink-0" />
                  )}
                </div>
                <span className="text-[11px] font-mono text-zinc-400 truncate mt-1">
                  {estLabel}
                </span>
              </motion.button>
            );
          })}
        </div>
      </div>
    </motion.div>
  );
}
