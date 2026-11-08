import React, { useState } from 'react';
import {
  formatBytes,
  formatTimestamp,
  normalizeFilenameDots,
  resolvePublicDownloadUrl,
} from '../utils/format.js';
import FileThumbnail from './FileThumbnail.jsx';
import {
  IconBroadcast,
  IconDownload,
  IconEdit,
  IconEye,
  IconSearch,
  IconTrash,
  IconUpload,
  IconX,
} from './Icons.jsx';

const FILE_KIND_FILTERS = [
  { id: 'all', label: 'All Files' },
  { id: 'pdf', label: 'PDF' },
  { id: 'excel', label: 'Excel / CSV' },
  { id: 'word', label: 'Word' },
  { id: 'video', label: 'Video' },
  { id: 'audio', label: 'Audio' },
  { id: 'image', label: 'Images' },
  { id: 'archive', label: 'Archives' },
  { id: 'document', label: 'Other Docs' },
];

function hasDistinctCaption(file) {
  const cap = String(file?.caption || '').trim();
  if (!cap) return false;
  const disp = String(file?.display_filename || '').trim();
  const tgName = String(file?.telegram_filename || '').trim();
  const dispNoExt = disp.replace(/\.[^/.]+$/, '');
  const capNorm = cap.toLowerCase().replace(/[\s._-]+/g, '');
  const dispNorm = disp.toLowerCase().replace(/[\s._-]+/g, '');
  const dispNoExtNorm = dispNoExt.toLowerCase().replace(/[\s._-]+/g, '');
  const tgNorm = tgName.toLowerCase().replace(/[\s._-]+/g, '');
  return capNorm !== dispNorm && capNorm !== dispNoExtNorm && capNorm !== tgNorm;
}

export default function FileBrowser({
  files,
  totalFiles,
  totalBytes,
  hasMore,
  loading,
  loadingMore,
  search,
  onSearchChange,
  fileKind,
  onFileKindChange,
  sortBy,
  sortDir,
  onSortChange,
  onLoadMore,
  onRenameFile,
  onDeleteFile,
  onStageFilesForUpload,
  onDownloadAndCopyLink,
  onPreviewFile,
  currentTopicTitle,
  isChannelMode,
}) {
  const [isDraggingOver, setIsDraggingOver] = useState(false);
  const [renameTarget, setRenameTarget] = useState(null);
  const [renameValue, setRenameValue] = useState('');
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [busyAction, setBusyAction] = useState(false);

  const toggleSort = (column) => {
    if (sortBy === column) {
      onSortChange(column, sortDir === 'asc' ? 'desc' : 'asc');
    } else {
      onSortChange(column, column === 'name' || column === 'type' ? 'asc' : 'desc');
    }
  };

  const handleRenameSubmit = async (e) => {
    e.preventDefault();
    if (!renameTarget || !renameValue.trim()) return;
    setBusyAction(true);
    try {
      await onRenameFile(renameTarget.message_id, normalizeFilenameDots(renameValue));
      setRenameTarget(null);
      setRenameValue('');
    } finally {
      setBusyAction(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setBusyAction(true);
    try {
      await onDeleteFile(deleteTarget.message_id);
      setDeleteTarget(null);
    } finally {
      setBusyAction(false);
    }
  };

  return (
    <div
      onDragOver={(e) => {
        e.preventDefault();
        if (!isDraggingOver) setIsDraggingOver(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setIsDraggingOver(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setIsDraggingOver(false);
        const dropped = Array.from(e.dataTransfer?.files || []);
        if (dropped.length > 0) {
          onStageFilesForUpload(dropped);
        }
      }}
      className="relative flex-1 flex flex-col min-w-0 min-h-0"
    >
      {/* Drag-and-drop glass overlay */}
      {isDraggingOver && (
        <div className="pointer-events-none fixed inset-0 z-30 glass-backdrop border-4 border-dashed border-sky-400 flex items-center justify-center p-6">
          <div className="glass-modal rounded-3xl px-8 py-7 text-center max-w-md">
            <IconUpload className="w-12 h-12 text-sky-500 mx-auto mb-3" />
            <p className="text-lg font-bold text-slate-900 dark:text-white">
              Drop files to upload into &ldquo;{currentTopicTitle}&rdquo;
            </p>
            <p className="text-sm text-slate-600 dark:text-slate-300 mt-1">
              Review filenames, captions, thumbnails, and order before sending to Telegram.
            </p>
          </div>
        </div>
      )}

      {/* Glass Toolbar: Search, Filter Pills, Sort Controls, and Upload Button */}
      <div className="glass-surface rounded-3xl p-3.5 sm:p-5 mb-3.5 space-y-3.5 shrink-0">
        <div className="flex flex-col md:flex-row items-stretch md:items-center justify-between gap-3">
          {/* Search Input */}
          <div className="relative flex-1 max-w-xl">
            <IconSearch className="w-4 h-4 text-slate-400 absolute left-4 top-1/2 -translate-y-1/2 pointer-events-none" />
            <input
              type="search"
              value={search}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder={
                isChannelMode
                  ? 'Search channel broadcasts by filename, caption, or format...'
                  : 'Search files by filename, caption, or file type...'
              }
              aria-label="Search indexed files"
              className="w-full pl-10 pr-9 py-2.5 rounded-2xl glass-input text-sm sm:text-base"
            />
            {search && (
              <button
                type="button"
                onClick={() => onSearchChange('')}
                className="absolute right-3 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                aria-label="Clear search query"
              >
                <IconX className="w-4 h-4" />
              </button>
            )}
          </div>

          {/* Sort Controls & Upload Action */}
          <div className="flex flex-wrap items-center justify-between sm:justify-end gap-2.5">
            <div className="flex items-center gap-2 text-sm">
              <label htmlFor="sort-by-select" className="text-slate-600 dark:text-slate-300 font-medium">
                Sort:
              </label>
              <select
                id="sort-by-select"
                value={sortBy}
                onChange={(e) => onSortChange(e.target.value, sortDir)}
                className="glass-input rounded-xl px-3 py-2 text-sm font-medium"
              >
                <option value="date" className="bg-white dark:bg-slate-900">Date</option>
                <option value="name" className="bg-white dark:bg-slate-900">Name</option>
                <option value="size" className="bg-white dark:bg-slate-900">Size</option>
                <option value="type" className="bg-white dark:bg-slate-900">Type</option>
              </select>
              <button
                type="button"
                onClick={() => onSortChange(sortBy, sortDir === 'asc' ? 'desc' : 'asc')}
                className="px-3 py-2 rounded-xl glass-input hover:bg-white/90 dark:hover:bg-slate-800 text-sm font-semibold"
                aria-label={`Sort direction: ${sortDir === 'asc' ? 'Ascending' : 'Descending'}`}
              >
                {sortDir === 'asc' ? '↑ Asc' : '↓ Desc'}
              </button>
            </div>

            <label
              className={`cursor-pointer inline-flex items-center justify-center gap-2 px-4 py-2.5 rounded-2xl text-white text-sm font-semibold shadow-md transition-all focus-within:ring-2 ${
                isChannelMode
                  ? 'bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 shadow-purple-500/25 focus-within:ring-purple-500'
                  : 'bg-gradient-to-r from-sky-500 to-indigo-600 hover:from-sky-400 hover:to-indigo-500 shadow-sky-500/25 focus-within:ring-sky-500'
              }`}
            >
              {isChannelMode ? <IconBroadcast className="w-4 h-4" /> : <IconUpload className="w-4 h-4" />}
              <span>{isChannelMode ? 'Publish to Channel' : 'Upload Files'}</span>
              <input
                type="file"
                multiple
                onChange={(e) => {
                  const selected = Array.from(e.target.files || []);
                  e.target.value = '';
                  if (selected.length > 0) {
                    onStageFilesForUpload(selected);
                  }
                }}
                className="sr-only"
              />
            </label>
          </div>
        </div>

        {/* File Kind Filter Pills & Summary */}
        <div className="flex flex-wrap items-center justify-between gap-3 pt-0.5">
          <div className="flex flex-wrap items-center gap-1.5" role="tablist" aria-label="Filter by file kind">
            {FILE_KIND_FILTERS.map((kind) => {
              const active = (fileKind || 'all') === kind.id;
              return (
                <button
                  key={kind.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => onFileKindChange(kind.id)}
                  className={`px-3.5 py-1.5 rounded-full text-xs sm:text-sm font-semibold transition-all focus:outline-none focus:ring-2 focus:ring-sky-500 ${
                    active
                      ? isChannelMode
                        ? 'bg-gradient-to-r from-purple-600 to-indigo-600 text-white shadow-sm'
                        : 'bg-gradient-to-r from-sky-500 to-indigo-600 text-white shadow-sm'
                      : 'glass-input hover:bg-white dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200'
                  }`}
                >
                  {kind.label}
                </button>
              );
            })}
          </div>

          <div className="text-xs sm:text-sm text-slate-600 dark:text-slate-300 font-medium">
            Showing <strong>{files.length}</strong> of <strong>{totalFiles}</strong> files ({formatBytes(totalBytes)})
          </div>
        </div>
      </div>

      {/* File List Surface — Generous spacing between Date (`190px`) and Actions (`184px`) with `md:gap-6` */}
      <div className="glass-surface rounded-3xl overflow-hidden flex-1 min-h-0 flex flex-col">
        {/* Desktop Column Headers */}
        <div className="hidden md:grid md:grid-cols-[minmax(0,1fr)_140px_190px_184px] items-center gap-6 px-6 py-3.5 bg-white/35 dark:bg-slate-950/35 border-b border-white/50 dark:border-white/10 text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300 shrink-0">
          <div>
            <button
              type="button"
              onClick={() => toggleSort('name')}
              className="inline-flex items-center gap-1.5 hover:text-slate-900 dark:hover:text-white focus:outline-none"
            >
              <span>{isChannelMode ? 'Channel File & Preview' : 'File & Preview'}</span>
              {sortBy === 'name' && <span>{sortDir === 'asc' ? '↑' : '↓'}</span>}
            </button>
          </div>
          <div>
            <button
              type="button"
              onClick={() => toggleSort('size')}
              className="inline-flex items-center gap-1.5 hover:text-slate-900 dark:hover:text-white focus:outline-none"
            >
              <span>{isChannelMode ? 'Size & Format' : 'Size & Folder'}</span>
              {sortBy === 'size' && <span>{sortDir === 'asc' ? '↑' : '↓'}</span>}
            </button>
          </div>
          <div>
            <button
              type="button"
              onClick={() => toggleSort('date')}
              className="inline-flex items-center gap-1.5 hover:text-slate-900 dark:hover:text-white focus:outline-none"
            >
              <span>Date</span>
              {sortBy === 'date' && <span>{sortDir === 'asc' ? '↑' : '↓'}</span>}
            </button>
          </div>
          <div className="text-right pr-1">Actions</div>
        </div>

        {/* Scrollable File Rows Container */}
        <div className="flex-1 overflow-y-auto divide-y divide-white/50 dark:divide-white/10">
          {loading ? (
            <div className="p-5 space-y-4" aria-busy="true">
              {[1, 2, 3, 4, 5].map((n) => (
                <div key={n} className="pt-4 first:pt-0 flex items-center justify-between gap-4 animate-pulse">
                  <div className="w-12 h-12 rounded-xl bg-white/60 dark:bg-slate-800 shrink-0" />
                  <div className="flex-1 space-y-2">
                    <div className="h-4 bg-white/60 dark:bg-slate-800 rounded w-3/5" />
                    <div className="h-3.5 bg-white/60 dark:bg-slate-800 rounded w-2/5" />
                  </div>
                  <div className="w-36 h-10 bg-white/60 dark:bg-slate-800 rounded-xl" />
                </div>
              ))}
            </div>
          ) : files.length === 0 ? (
            <div className="flex-1 flex flex-col items-center justify-center py-16 px-4 text-center">
              <div className="w-14 h-14 rounded-2xl bg-white/70 dark:bg-slate-800/80 flex items-center justify-center text-sky-500 mb-3 shadow-xs">
                {isChannelMode ? <IconBroadcast className="w-7 h-7 text-purple-500" /> : <IconUpload className="w-7 h-7" />}
              </div>
              <h3 className="text-base font-bold text-slate-900 dark:text-white">
                {isChannelMode ? 'No channel broadcasts indexed yet' : 'No indexed files found'}
              </h3>
              <p className="text-sm text-slate-600 dark:text-slate-400 max-w-md mt-1">
                Drag and drop files anywhere here or click{' '}
                <strong>{isChannelMode ? 'Publish to Channel' : 'Upload Files'}</strong> above to upload into{' '}
                <strong>{currentTopicTitle}</strong>.
              </p>
            </div>
          ) : (
            files.map((file) => {
              const publicBearerUrl = resolvePublicDownloadUrl(file);
              const showCaption = hasDistinctCaption(file);

              return (
                <div
                  key={`${file.chat_id || 0}-${file.message_id}`}
                  className="p-4 sm:px-6 sm:py-3.5 flex flex-col md:grid md:grid-cols-[minmax(0,1fr)_140px_190px_184px] md:items-center gap-3 md:gap-6 hover:bg-white/40 dark:hover:bg-white/5 transition-colors"
                >
                  {/* Column 1: Thumbnail/Logo + Clickable Filename (Opens Preview Popup) */}
                  <div className="flex items-center gap-3.5 min-w-0">
                    <button
                      type="button"
                      onClick={() => onPreviewFile(file)}
                      className="focus:outline-none rounded-xl shrink-0 hover:scale-105 transition-transform"
                      title={`Preview ${file.display_filename}`}
                    >
                      <FileThumbnail file={file} sizeClass="w-12 h-12" />
                    </button>
                    <div className="min-w-0 flex-1">
                      <button
                        type="button"
                        onClick={() => onPreviewFile(file)}
                        className="block w-full text-left text-sm sm:text-base font-semibold text-slate-900 dark:text-white hover:text-sky-600 dark:hover:text-sky-400 truncate focus:outline-none focus:underline"
                        title={`${file.display_filename}${file.caption ? ` — ${file.caption}` : ''}`}
                      >
                        {file.display_filename}
                      </button>
                      {showCaption ? (
                        <p
                          className="text-xs sm:text-sm text-slate-500 dark:text-slate-400 truncate mt-0.5"
                          title={file.caption}
                        >
                          {file.caption}
                        </p>
                      ) : (
                        <p className="text-xs text-slate-400 dark:text-slate-500 truncate mt-0.5">
                          {file.mime_type}
                        </p>
                      )}
                    </div>
                  </div>

                  {/* Column 2 (140px): Size & Folder/Format */}
                  <div className="flex md:flex-col items-center md:items-start justify-between gap-1.5 min-w-0">
                    <span className="text-sm font-mono font-bold text-slate-800 dark:text-slate-100 whitespace-nowrap">
                      {formatBytes(file.size)}
                    </span>
                    {isChannelMode ? (
                      <span className="inline-flex items-center px-2.5 py-0.5 rounded-lg bg-purple-500/15 text-purple-700 dark:text-purple-300 text-xs font-semibold uppercase tracking-wide">
                        {file.file_kind}
                      </span>
                    ) : (
                      <span
                        className="inline-flex items-center px-2.5 py-0.5 rounded-lg bg-white/70 dark:bg-slate-800/90 text-xs font-medium text-slate-700 dark:text-slate-300 truncate max-w-full"
                        title={file.topic_title}
                      >
                        {file.topic_title}
                      </span>
                    )}
                  </div>

                  {/* Column 3 (190px + pr-3): Date with generous clearance before the Preview Eye button */}
                  <div className="text-xs sm:text-sm text-slate-600 dark:text-slate-300 font-medium whitespace-nowrap md:pr-3">
                    {formatTimestamp(file.date)}
                  </div>

                  {/* Column 4 (184px + md:pl-2): Icon-Only Actions: [Preview] [Download] [Edit] [Delete] */}
                  <div className="flex items-center justify-end gap-2 pt-2 md:pt-0 md:pl-2 border-t md:border-t-0 border-white/40 dark:border-white/10 shrink-0">
                    <button
                      type="button"
                      onClick={() => onPreviewFile(file)}
                      className="p-2.5 rounded-xl glass-input hover:bg-white dark:hover:bg-slate-800 text-sky-600 dark:text-sky-300 shrink-0 transition-transform active:scale-95"
                      title={`Preview ${file.display_filename}`}
                      aria-label={`Preview ${file.display_filename}`}
                    >
                      <IconEye className="w-4 h-4" />
                    </button>

                    <a
                      href={publicBearerUrl}
                      download={file.display_filename}
                      onClick={() => onDownloadAndCopyLink(file, publicBearerUrl)}
                      className={`p-2.5 rounded-xl text-white shadow-md transition-all focus:outline-none focus:ring-2 shrink-0 active:scale-95 ${
                        isChannelMode
                          ? 'bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 shadow-purple-500/25 focus:ring-purple-500'
                          : 'bg-gradient-to-r from-sky-500 to-indigo-600 hover:from-sky-400 hover:to-indigo-500 shadow-sky-500/25 focus:ring-sky-500'
                      }`}
                      title={`Download & copy direct link (${publicBearerUrl})`}
                      aria-label={`Download ${file.display_filename}`}
                    >
                      <IconDownload className="w-4 h-4" />
                    </a>

                    <button
                      type="button"
                      onClick={() => {
                        setRenameTarget(file);
                        setRenameValue(file.display_filename);
                      }}
                      className="p-2.5 rounded-xl glass-input hover:bg-white dark:hover:bg-slate-800 text-slate-600 dark:text-slate-200 shrink-0"
                      title="Rename download filename"
                      aria-label={`Rename ${file.display_filename}`}
                    >
                      <IconEdit className="w-4 h-4" />
                    </button>

                    <button
                      type="button"
                      onClick={() => setDeleteTarget(file)}
                      className="p-2.5 rounded-xl glass-input hover:bg-rose-500/20 text-slate-600 hover:text-rose-600 dark:text-slate-200 dark:hover:text-rose-400 shrink-0"
                      title="Delete file from Telegram and index"
                      aria-label={`Delete ${file.display_filename}`}
                    >
                      <IconTrash className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              );
            })
          )}

          {/* Load More Pagination Bar */}
          {hasMore && (
            <div className="p-4 flex justify-center">
              <button
                type="button"
                disabled={loadingMore}
                onClick={onLoadMore}
                className="px-6 py-2.5 rounded-2xl glass-input hover:bg-white dark:hover:bg-slate-800 text-sm font-semibold text-slate-800 dark:text-slate-100 shadow-xs disabled:opacity-50"
              >
                {loadingMore ? 'Loading more files...' : `Load More Files (${files.length} / ${totalFiles})`}
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Rename File Glass Modal */}
      {renameTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center glass-backdrop p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="glass-modal rounded-3xl max-w-md w-full p-6 sm:p-7">
            <h3 className="text-lg font-bold text-slate-900 dark:text-white mb-2">
              Rename Indexed File
            </h3>
            <p className="text-sm text-slate-600 dark:text-slate-300 mb-4 leading-relaxed">
              Spaces are automatically converted to dots (<code className="font-mono">.</code>). Custom filenames are preserved across Telegram syncs.
            </p>
            <form onSubmit={handleRenameSubmit} className="space-y-5">
              <div>
                <label htmlFor="rename-file-input" className="block text-sm font-semibold text-slate-700 dark:text-slate-200 mb-2">
                  Download Filename
                </label>
                <input
                  id="rename-file-input"
                  type="text"
                  autoFocus
                  maxLength={255}
                  value={renameValue}
                  onChange={(e) => setRenameValue(e.target.value.replace(/\s+/g, '.'))}
                  className="w-full glass-input rounded-xl px-4 py-2.5 text-sm"
                />
                <p className="text-xs text-slate-500 dark:text-slate-400 mt-1.5 break-all">
                  Telegram original: {renameTarget.telegram_filename}
                </p>
              </div>
              <div className="flex justify-end gap-2.5">
                <button
                  type="button"
                  onClick={() => setRenameTarget(null)}
                  className="px-4 py-2.5 rounded-xl text-sm font-semibold text-slate-700 dark:text-slate-300"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={busyAction || !renameValue.trim()}
                  className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-sky-500 to-indigo-600 text-white text-sm font-semibold"
                >
                  {busyAction ? 'Saving...' : 'Save Filename'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Delete File Glass Confirmation Modal */}
      {deleteTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center glass-backdrop p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="glass-modal rounded-3xl max-w-md w-full p-6 sm:p-7">
            <h3 className="text-lg font-bold text-rose-600 dark:text-rose-400 mb-2.5">
              Delete File from Telegram?
            </h3>
            <p className="text-sm text-slate-700 dark:text-slate-300 leading-relaxed mb-6 break-words">
              Are you sure you want to delete <strong>{deleteTarget.display_filename}</strong>? This will permanently revoke the message in Telegram and remove it from the SQLite index.
            </p>
            <div className="flex justify-end gap-2.5">
              <button
                type="button"
                onClick={() => setDeleteTarget(null)}
                className="px-4 py-2.5 rounded-xl text-sm font-semibold text-slate-700 dark:text-slate-300"
              >
                Cancel
              </button>
              <button
                type="button"
                disabled={busyAction}
                onClick={handleConfirmDelete}
                className="px-5 py-2.5 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-sm font-semibold"
              >
                {busyAction ? 'Deleting...' : 'Delete File'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
