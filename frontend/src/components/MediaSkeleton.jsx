import { motion } from "framer-motion";

export function MediaSkeleton() {
  return (
    <motion.div
      initial={{ opacity: 0, y: 10 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -6 }}
      transition={{ duration: 0.25 }}
      className="rounded-3xl bg-white/[0.04] border border-white/[0.08] p-4 space-y-4 backdrop-blur-xl shadow-2xl"
      aria-label="Loading media metadata"
    >
      <div className="relative w-full aspect-video rounded-2xl bg-white/[0.06] overflow-hidden">
        <div className="absolute inset-0 bg-gradient-to-r from-transparent via-white/[0.06] to-transparent animate-pulse" />
      </div>

      <div className="space-y-2.5 px-0.5">
        <div className="flex items-center gap-2">
          <div className="h-5 w-24 rounded-full bg-white/[0.07] animate-pulse" />
          <div className="h-5 w-14 rounded-full bg-white/[0.05] animate-pulse" />
        </div>
        <div className="h-5 w-11/12 rounded-lg bg-white/[0.07] animate-pulse" />
        <div className="h-5 w-2/3 rounded-lg bg-white/[0.05] animate-pulse" />
      </div>

      <div className="h-12 w-full rounded-2xl bg-white/[0.05] animate-pulse" />

      <div className="grid grid-cols-2 gap-2.5">
        <div className="h-14 rounded-2xl bg-white/[0.05] animate-pulse" />
        <div className="h-14 rounded-2xl bg-white/[0.05] animate-pulse" />
        <div className="h-14 rounded-2xl bg-white/[0.05] animate-pulse" />
        <div className="h-14 rounded-2xl bg-white/[0.05] animate-pulse" />
      </div>

      <div className="h-[54px] w-full rounded-2xl bg-indigo-500/20 animate-pulse" />
    </motion.div>
  );
}
