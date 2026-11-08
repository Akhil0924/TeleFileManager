import React from 'react';
import { formatBytes, formatDuration, formatSpeed } from '../utils/format.js';
import {
  IconCheck,
  IconChevronLeft,
  IconChevronRight,
  IconUpload,
  IconX,
} from './Icons.jsx';

/**
 * Floating Rounded-3xl Vertical Upload Tasks Aside Island.
 *
 * - Rounded corners (`rounded-3xl`) when expanded and when collapsed
 * - Spaced from screen edges
 * - Uses `h-fit max-h-full` so it only scrolls up to the end of the upload tasks
 */
export default function UploadActivityArea({
  stageProgress,
  uploadTasks,
  onCancelSingleTask,
  onCancelAllTasks,
  onClearCompleted,
  collapsed,
  onToggleCollapsed,
  mobileOpen,
  onCloseMobile,
}) {
  const hasStageActivity = Boolean(stageProgress && stageProgress.active);
  const tasks = Array.isArray(uploadTasks) ? uploadTasks : [];

  const activeCount =
    (hasStageActivity ? 1 : 0) +
    tasks.filter((t) => t.status === 'queued' || t.status === 'uploading' || t.status === 'receiving').length;

  const hasFinishedTasks = tasks.some(
    (t) => t.status === 'completed' || t.status === 'failed' || t.status === 'cancelled'
  );

  // Collapsed floating rounded glass island on desktop when collapsed === true
  if (collapsed && !mobileOpen) {
    return (
      <aside className="hidden xl:flex flex-col items-center py-4 px-2.5 gap-3 glass-surface rounded-3xl w-16 h-fit max-h-full shrink-0 select-none">
        <button
          type="button"
          onClick={onToggleCollapsed}
          className="p-2.5 rounded-2xl glass-input hover:bg-white dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-sky-500"
          aria-label="Expand upload tasks sidebar"
          title="Expand Upload Tasks Sidebar"
        >
          <IconChevronLeft className="w-5 h-5" />
        </button>

        <button
          type="button"
          onClick={onToggleCollapsed}
          className="relative w-10 h-10 rounded-2xl glass-input flex items-center justify-center text-sky-500 hover:bg-white dark:hover:bg-slate-800"
          title={`Upload Tasks (${activeCount} active, ${tasks.length} total)`}
        >
          <IconUpload className="w-5 h-5" />
          {(activeCount > 0 || tasks.length > 0) && (
            <span
              className={`absolute -top-1.5 -right-1.5 w-5 h-5 rounded-full text-[10px] font-bold flex items-center justify-center ${
                activeCount > 0
                  ? 'bg-sky-500 text-white animate-pulse'
                  : 'bg-slate-300 dark:bg-slate-700 text-slate-800 dark:text-slate-200'
              }`}
            >
              {activeCount || tasks.length}
            </span>
          )}
        </button>
      </aside>
    );
  }

  const asideBody = (
    <div
      className={`flex flex-col glass-surface w-80 sm:w-96 select-none overflow-hidden ${
        mobileOpen ? 'h-full rounded-l-3xl' : 'rounded-3xl h-fit max-h-full'
      }`}
    >
      {/* Aside Header */}
      <div className="px-4 py-4 border-b border-white/50 dark:border-white/10 flex items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2.5 min-w-0">
          <span
            className={`w-2.5 h-2.5 rounded-full shrink-0 ${
              activeCount > 0 ? 'bg-sky-500 animate-ping' : 'bg-emerald-500'
            }`}
          />
          <div className="min-w-0">
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200 truncate">
              Upload Tasks ({tasks.length + (hasStageActivity ? 1 : 0)})
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              {activeCount > 0 ? `${activeCount} active in queue` : 'All uploads idle'}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-1.5 shrink-0">
          {activeCount > 0 && (
            <button
              type="button"
              onClick={onCancelAllTasks}
              className="px-2.5 py-1.5 rounded-xl bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/30 text-rose-600 dark:text-rose-300 text-xs font-semibold transition-colors"
              title="Cancel all active and queued upload tasks"
            >
              Cancel All
            </button>
          )}
          {hasFinishedTasks && (
            <button
              type="button"
              onClick={onClearCompleted}
              className="px-2.5 py-1.5 rounded-xl hover:bg-white/60 dark:hover:bg-white/10 text-xs font-semibold text-slate-600 dark:text-slate-300"
              title="Clear finished and cancelled tasks"
            >
              Clear Done
            </button>
          )}
          {!mobileOpen && (
            <button
              type="button"
              onClick={onToggleCollapsed}
              className="hidden xl:inline-flex p-1.5 rounded-xl glass-input hover:bg-white dark:hover:bg-slate-800 text-slate-600 dark:text-slate-300"
              aria-label="Collapse upload tasks sidebar"
              title="Collapse Upload Tasks Sidebar"
            >
              <IconChevronRight className="w-4 h-4" />
            </button>
          )}
          {mobileOpen && (
            <button
              type="button"
              onClick={onCloseMobile}
              className="xl:hidden p-1.5 rounded-xl text-slate-500 hover:bg-white/60 dark:hover:bg-white/10"
              aria-label="Close upload tasks drawer"
            >
              <IconX className="w-5 h-5" />
            </button>
          )}
        </div>
      </div>

      {/* Vertical Task List — scrolls only up to the end of the tasks */}
      <div className="overflow-y-auto p-3.5 space-y-3">
        {!hasStageActivity && tasks.length === 0 ? (
          <div className="flex flex-col items-center justify-center text-center py-8 px-4">
            <div className="w-11 h-11 rounded-2xl bg-white/60 dark:bg-slate-800/70 flex items-center justify-center text-slate-400 mb-2.5">
              <IconUpload className="w-5 h-5" />
            </div>
            <p className="text-sm font-semibold text-slate-700 dark:text-slate-300">
              No Active Upload Tasks
            </p>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 leading-relaxed">
              Queued and active uploads appear vertically here with live speed, ETA, elapsed time, and cancel controls.
            </p>
          </div>
        ) : (
          <>
            {hasStageActivity && (
              <div className="glass-card rounded-2xl p-4 space-y-3 border-sky-400/50 dark:border-sky-500/40">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 flex-1">
                    <span className="inline-block text-[11px] font-bold uppercase tracking-wider text-sky-600 dark:text-sky-400 mb-0.5">
                      Staging to Server
                    </span>
                    <div
                      className="text-sm font-semibold text-slate-900 dark:text-white break-all leading-snug"
                      title={stageProgress.label}
                    >
                      {stageProgress.label || 'Uploading multipart stream...'}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={onCancelAllTasks}
                    className="px-2.5 py-1 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 text-rose-600 dark:text-rose-300 text-xs font-semibold shrink-0"
                  >
                    Cancel
                  </button>
                </div>

                <div className="flex items-center justify-end gap-2.5">
                  <div className="flex-1 h-2 rounded-full bg-slate-200/80 dark:bg-slate-800 overflow-hidden">
                    <div
                      className="h-full bg-gradient-to-r from-sky-500 to-indigo-500 transition-all duration-200"
                      style={{ width: `${Math.min(100, stageProgress.percent || 0)}%` }}
                    />
                  </div>
                  <span className="text-xs font-mono font-bold text-sky-600 dark:text-sky-300 text-right w-12">
                    {(stageProgress.percent || 0).toFixed(1)}%
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-2 pt-1 text-xs text-slate-600 dark:text-slate-300">
                  <div>
                    <span className="text-slate-400 dark:text-slate-500 block">Size</span>
                    <span className="font-semibold">{formatBytes(stageProgress.total)}</span>
                  </div>
                  <div>
                    <span className="text-slate-400 dark:text-slate-500 block">Uploaded</span>
                    <span className="font-semibold">{formatBytes(stageProgress.loaded)}</span>
                  </div>
                  <div>
                    <span className="text-slate-400 dark:text-slate-500 block">Speed</span>
                    <span className="font-semibold">{formatSpeed(stageProgress.speedBps)}</span>
                  </div>
                  <div>
                    <span className="text-slate-400 dark:text-slate-500 block">ETA / Elapsed</span>
                    <span className="font-semibold">
                      {formatDuration(stageProgress.etaSeconds)} / {formatDuration(stageProgress.elapsedSec)}
                    </span>
                  </div>
                </div>
              </div>
            )}

            {tasks.map((task) => {
              const isCompleted = task.status === 'completed';
              const isFailed = task.status === 'failed';
              const isCancelled = task.status === 'cancelled';
              const isActive = task.status === 'queued' || task.status === 'uploading' || task.status === 'receiving';
              const pct = isCompleted ? 100 : Number(task.progress_percent || 0);

              return (
                <div
                  key={task.item_id}
                  className="glass-card rounded-2xl p-4 space-y-3 transition-all"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-1.5 mb-1">
                        <span className="px-2 py-0.5 rounded-md bg-white/70 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono text-xs font-semibold">
                          #{task.queue_position}
                        </span>
                        <span
                          className={`text-xs font-bold uppercase tracking-wider ${
                            isCompleted
                              ? 'text-emerald-600 dark:text-emerald-400'
                              : isFailed || isCancelled
                                ? 'text-rose-600 dark:text-rose-400'
                                : 'text-sky-600 dark:text-sky-400'
                          }`}
                        >
                          {task.status}
                        </span>
                      </div>
                      <div
                        className="text-sm font-semibold text-slate-900 dark:text-white break-all leading-snug"
                        title={task.display_title}
                      >
                        {task.display_title}
                      </div>
                    </div>

                    {isActive ? (
                      <button
                        type="button"
                        onClick={() => onCancelSingleTask(task.item_id)}
                        className="px-2.5 py-1 rounded-xl bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/30 text-rose-600 dark:text-rose-300 text-xs font-semibold shrink-0"
                        title={`Cancel upload of ${task.display_title}`}
                      >
                        Cancel
                      </button>
                    ) : (
                      <span className="w-6 h-6 inline-flex items-center justify-center rounded-full shrink-0">
                        {isCompleted ? (
                          <span className="w-6 h-6 rounded-full bg-emerald-500/20 text-emerald-600 dark:text-emerald-300 inline-flex items-center justify-center">
                            <IconCheck className="w-4 h-4" />
                          </span>
                        ) : (
                          <span className="w-6 h-6 rounded-full bg-rose-500/20 text-rose-600 dark:text-rose-300 inline-flex items-center justify-center">
                            <IconX className="w-4 h-4" />
                          </span>
                        )}
                      </span>
                    )}
                  </div>

                  <div className="flex items-center justify-end gap-2.5">
                    <div
                      className="flex-1 h-2 rounded-full bg-slate-200/80 dark:bg-slate-800 overflow-hidden"
                      role="progressbar"
                      aria-valuenow={Math.round(pct)}
                      aria-valuemin={0}
                      aria-valuemax={100}
                    >
                      <div
                        className={`h-full transition-all duration-200 ${
                          isFailed || isCancelled
                            ? 'bg-rose-500'
                            : isCompleted
                              ? 'bg-emerald-500'
                              : 'bg-gradient-to-r from-sky-500 to-indigo-500'
                        }`}
                        style={{ width: `${Math.min(100, Math.max(0, pct))}%` }}
                      />
                    </div>
                    <span className="w-12 text-xs font-mono font-bold text-right text-slate-700 dark:text-slate-200">
                      {pct.toFixed(1)}%
                    </span>
                  </div>

                  <div className="grid grid-cols-2 gap-y-2 gap-x-3 pt-1 text-xs text-slate-600 dark:text-slate-300 border-t border-white/40 dark:border-white/5">
                    <div>
                      <span className="text-slate-400 dark:text-slate-500 block">Total Size</span>
                      <span className="font-semibold">{formatBytes(task.total_size)}</span>
                    </div>
                    <div>
                      <span className="text-slate-400 dark:text-slate-500 block">Uploaded Size</span>
                      <span className="font-semibold">{formatBytes(task.uploaded_size)}</span>
                    </div>
                    <div>
                      <span className="text-slate-400 dark:text-slate-500 block">Speed</span>
                      <span className="font-semibold">{formatSpeed(task.speed_bps)}</span>
                    </div>
                    <div>
                      <span className="text-slate-400 dark:text-slate-500 block">ETA</span>
                      <span className="font-semibold">
                        {isCompleted ? '00m 00s' : formatDuration(task.eta_seconds)}
                      </span>
                    </div>
                    <div className="col-span-2 flex items-center justify-between">
                      <span className="text-slate-400 dark:text-slate-500">Elapsed Time</span>
                      <span className="font-semibold">{formatDuration(task.elapsed_seconds)}</span>
                    </div>
                  </div>

                  {task.error && (
                    <div className="text-xs text-rose-600 dark:text-rose-400 bg-rose-500/10 rounded-xl px-3 py-1.5 break-words">
                      {task.error}
                    </div>
                  )}
                </div>
              );
            })}
          </>
        )}
      </div>
    </div>
  );

  return (
    <>
      <aside className="hidden xl:flex flex-col shrink-0 max-h-full">{asideBody}</aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex justify-end xl:hidden">
          <div
            className="fixed inset-0 glass-backdrop"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <div className="relative z-10 flex h-full">{asideBody}</div>
        </div>
      )}
    </>
  );
}
