import { motion } from "framer-motion";
import { Film, Headphones } from "lucide-react";

const TABS = [
  { id: "video", label: "Video + Audio", icon: Film },
  { id: "audio", label: "Audio Only", icon: Headphones },
];

export function ModeToggle({ mode, onChange, disableVideo = false }) {
  return (
    <div
      role="tablist"
      aria-label="Download mode"
      className="relative grid grid-cols-2 p-1 rounded-2xl bg-black/40 border border-white/[0.08]"
    >
      {TABS.map((tab) => {
        const Icon = tab.icon;
        const isActive = mode === tab.id;
        const isDisabled = tab.id === "video" && disableVideo;

        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={isActive}
            disabled={isDisabled}
            onClick={() => !isDisabled && onChange(tab.id)}
            className={`relative z-10 flex items-center justify-center gap-2 min-h-[46px] px-3 rounded-xl text-sm font-medium transition-colors select-none ${
              isDisabled
                ? "text-zinc-600 cursor-not-allowed"
                : isActive
                ? "text-white"
                : "text-zinc-400 hover:text-zinc-200"
            }`}
          >
            {isActive && (
              <motion.div
                layoutId="mode-segmented-indicator"
                transition={{ type: "spring", stiffness: 420, damping: 32 }}
                className="absolute inset-0 rounded-xl bg-white/[0.11] border border-white/[0.12] shadow-sm"
              />
            )}
            <Icon className="relative z-10 w-4 h-4 shrink-0" />
            <span className="relative z-10 truncate">{tab.label}</span>
          </button>
        );
      })}
    </div>
  );
}
