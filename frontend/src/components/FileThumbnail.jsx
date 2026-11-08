import React, { useState } from 'react';

/**
 * Determine the visual logo type and badge styling for a file when no Telegram
 * thumbnail is available (or while the thumbnail is loading).
 */
export function resolveFileLogoStyle(file) {
  const filename = String(file?.display_filename || file?.telegram_filename || '').toLowerCase();
  const mime = String(file?.mime_type || '').toLowerCase();
  const kind = String(file?.file_kind || '').toLowerCase();

  if (kind === 'pdf' || filename.endsWith('.pdf') || mime === 'application/pdf') {
    return {
      badge: 'PDF',
      bg: 'bg-rose-500/15 dark:bg-rose-500/20 border-rose-400/40 dark:border-rose-500/35',
      text: 'text-rose-600 dark:text-rose-300',
      accent: '#f43f5e',
    };
  }

  if (
    kind === 'excel' ||
    /\.(xlsx?|csv|tsv|ods)$/.test(filename) ||
    mime.includes('spreadsheet') ||
    mime.includes('excel') ||
    mime.includes('csv')
  ) {
    return {
      badge: 'XLS',
      bg: 'bg-emerald-500/15 dark:bg-emerald-500/20 border-emerald-400/40 dark:border-emerald-500/35',
      text: 'text-emerald-600 dark:text-emerald-300',
      accent: '#10b981',
    };
  }

  if (
    kind === 'word' ||
    /\.(docx?|odt|rtf)$/.test(filename) ||
    mime.includes('word') ||
    mime.includes('msword')
  ) {
    return {
      badge: 'DOC',
      bg: 'bg-blue-500/15 dark:bg-blue-500/20 border-blue-400/40 dark:border-blue-500/35',
      text: 'text-blue-600 dark:text-blue-300',
      accent: '#3b82f6',
    };
  }

  if (
    kind === 'powerpoint' ||
    /\.(pptx?|odp|key)$/.test(filename) ||
    mime.includes('presentation') ||
    mime.includes('powerpoint')
  ) {
    return {
      badge: 'PPT',
      bg: 'bg-orange-500/15 dark:bg-orange-500/20 border-orange-400/40 dark:border-orange-500/35',
      text: 'text-orange-600 dark:text-orange-300',
      accent: '#f97316',
    };
  }

  if (
    kind === 'archive' ||
    /\.(zip|rar|7z|tar|gz|tgz|bz2|xz|zst)$/.test(filename) ||
    mime.includes('zip') ||
    mime.includes('compressed') ||
    mime.includes('tar')
  ) {
    return {
      badge: 'ZIP',
      bg: 'bg-amber-500/15 dark:bg-amber-500/20 border-amber-400/40 dark:border-amber-500/35',
      text: 'text-amber-600 dark:text-amber-300',
      accent: '#f59e0b',
    };
  }

  if (kind === 'video' || mime.startsWith('video/') || /\.(mp4|mkv|mov|webm|avi)$/.test(filename)) {
    return {
      badge: 'VID',
      bg: 'bg-purple-500/15 dark:bg-purple-500/20 border-purple-400/40 dark:border-purple-500/35',
      text: 'text-purple-600 dark:text-purple-300',
      accent: '#a855f7',
    };
  }

  if (kind === 'audio' || mime.startsWith('audio/') || /\.(mp3|flac|wav|ogg|m4a)$/.test(filename)) {
    return {
      badge: 'AUD',
      bg: 'bg-pink-500/15 dark:bg-pink-500/20 border-pink-400/40 dark:border-pink-500/35',
      text: 'text-pink-600 dark:text-pink-300',
      accent: '#ec4899',
    };
  }

  if (
    kind === 'image' ||
    kind === 'animation' ||
    mime.startsWith('image/') ||
    /\.(jpe?g|png|webp|gif|svg|bmp)$/.test(filename)
  ) {
    return {
      badge: 'IMG',
      bg: 'bg-cyan-500/15 dark:bg-cyan-500/20 border-cyan-400/40 dark:border-cyan-500/35',
      text: 'text-cyan-600 dark:text-cyan-300',
      accent: '#06b6d4',
    };
  }

  if (
    kind === 'code' ||
    /\.(py|js|jsx|ts|tsx|json|yaml|yml|md|txt|sh|html|css|sql)$/.test(filename) ||
    mime.startsWith('text/')
  ) {
    return {
      badge: 'TXT',
      bg: 'bg-indigo-500/15 dark:bg-indigo-500/20 border-indigo-400/40 dark:border-indigo-500/35',
      text: 'text-indigo-600 dark:text-indigo-300',
      accent: '#6366f1',
    };
  }

  return {
    badge: 'FILE',
    bg: 'bg-sky-500/15 dark:bg-sky-500/20 border-sky-400/40 dark:border-sky-500/35',
    text: 'text-sky-600 dark:text-sky-300',
    accent: '#0ea5e9',
  };
}

/**
 * Renders the Telegram thumbnail image if available (`/api/files/{message_id}/thumb`),
 * falling back to a rich file-type logo emblem (PDF, Excel, Word, PPT, ZIP, Video, Audio, etc.).
 */
export default function FileThumbnail({ file, sizeClass = 'w-12 h-12' }) {
  const [imgFailed, setImgFailed] = useState(false);
  const logo = resolveFileLogoStyle(file);
  const thumbUrl = file?.thumb_url || (file?.has_thumb ? `/api/files/${file.message_id}/thumb` : null);

  if (thumbUrl && !imgFailed) {
    return (
      <div
        className={`${sizeClass} relative rounded-xl overflow-hidden border border-white/60 dark:border-white/15 bg-slate-900/20 shrink-0 shadow-xs`}
      >
        <img
          src={thumbUrl}
          alt={file.display_filename}
          loading="lazy"
          onError={() => setImgFailed(true)}
          className="w-full h-full object-cover"
        />
        <span
          className="absolute bottom-0 right-0 px-1 py-0.2 text-[9px] font-extrabold uppercase tracking-tight bg-black/70 text-white rounded-tl-md"
        >
          {logo.badge}
        </span>
      </div>
    );
  }

  return (
    <div
      className={`${sizeClass} rounded-xl border ${logo.bg} ${logo.text} flex flex-col items-center justify-center shrink-0 shadow-xs select-none`}
      title={`${logo.badge} (${file?.mime_type || 'document'})`}
    >
      <svg
        className="w-5 h-5 mb-0.5 opacity-90"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
        aria-hidden="true"
      >
        {logo.badge === 'XLS' ? (
          <>
            <rect x="3" y="3" width="18" height="18" rx="2" />
            <line x1="3" y1="9" x2="21" y2="9" />
            <line x1="3" y1="15" x2="21" y2="15" />
            <line x1="9" y1="3" x2="9" y2="21" />
          </>
        ) : logo.badge === 'VID' ? (
          <>
            <polygon points="10 8 16 12 10 16 10 8" fill="currentColor" />
            <rect x="2" y="4" width="20" height="16" rx="3" />
          </>
        ) : logo.badge === 'AUD' ? (
          <>
            <path d="M9 18V5l12-2v13" />
            <circle cx="6" cy="18" r="3" />
            <circle cx="18" cy="16" r="3" />
          </>
        ) : logo.badge === 'ZIP' ? (
          <>
            <rect x="2" y="3" width="20" height="5" rx="1" />
            <path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8" />
            <line x1="10" y1="12" x2="14" y2="12" />
          </>
        ) : logo.badge === 'IMG' ? (
          <>
            <rect x="3" y="3" width="18" height="18" rx="2" />
            <circle cx="8.5" cy="8.5" r="1.5" />
            <polyline points="21 15 16 10 5 21" />
          </>
        ) : (
          <>
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
            <polyline points="14 2 14 8 20 8" />
            <line x1="16" y1="13" x2="8" y2="13" />
            <line x1="16" y1="17" x2="8" y2="17" />
          </>
        )}
      </svg>
      <span className="text-[10px] font-extrabold tracking-wider leading-none">{logo.badge}</span>
    </div>
  );
}
