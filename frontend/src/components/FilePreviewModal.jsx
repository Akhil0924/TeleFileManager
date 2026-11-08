import React, { useEffect, useRef, useState } from 'react';
import { api } from '../api.js';
import { formatBytes, resolvePublicDownloadUrl } from '../utils/format.js';
import FileThumbnail from './FileThumbnail.jsx';
import { IconDownload, IconX } from './Icons.jsx';

/**
 * Determine how a file should be previewed in the modal.
 * Categories:
 * - 'pdf': Inline PDF viewer via `/d/...?inline=1`
 * - 'video': HTML5 streaming video player with multi-audio-track switcher & playback rate controls
 * - 'audio': HTML5 streaming audio player with playback rate controls
 * - 'image': Interactive zoomable image viewer
 * - 'structured': Excel (.xlsx, .csv, .tsv), Word (.docx), PowerPoint (.pptx), Text/JSON/Code (.txt, .json, .md, .py, .js, etc.)
 * - 'unsupported': Binary archives (.zip, .rar, .7z, .iso) with direct download prompt
 */
export function resolvePreviewMode(file) {
  const filename = String(file?.display_filename || file?.telegram_filename || '').toLowerCase();
  const mime = String(file?.mime_type || '').toLowerCase();
  const kind = String(file?.file_kind || '').toLowerCase();

  if (kind === 'pdf' || filename.endsWith('.pdf') || mime === 'application/pdf') {
    return 'pdf';
  }
  if (
    kind === 'video' ||
    mime.startsWith('video/') ||
    /\.(mp4|mkv|webm|mov|avi|m4v)$/.test(filename)
  ) {
    return 'video';
  }
  if (
    kind === 'audio' ||
    mime.startsWith('audio/') ||
    /\.(mp3|flac|wav|ogg|m4a|aac)$/.test(filename)
  ) {
    return 'audio';
  }
  if (
    kind === 'image' ||
    kind === 'animation' ||
    mime.startsWith('image/') ||
    /\.(jpe?g|png|webp|gif|svg|bmp)$/.test(filename)
  ) {
    return 'image';
  }
  if (
    kind === 'excel' ||
    kind === 'word' ||
    kind === 'powerpoint' ||
    kind === 'code' ||
    /\.(xlsx|csv|tsv|docx|pptx|txt|json|md|py|js|jsx|ts|tsx|html|css|xml|yaml|yml|sql|log|sh|ini|env)$/.test(
      filename
    ) ||
    mime.startsWith('text/') ||
    mime.includes('json') ||
    mime.includes('xml') ||
    mime.includes('spreadsheetml') ||
    mime.includes('wordprocessingml') ||
    mime.includes('presentationml')
  ) {
    return 'structured';
  }
  return 'unsupported';
}

export default function FilePreviewModal({ file, onClose, onDownloadAndCopyLink }) {
  const videoRef = useRef(null);
  const [playbackSpeed, setPlaybackSpeed] = useState(1);
  const [audioTracks, setAudioTracks] = useState([]);
  const [selectedAudioTrack, setSelectedAudioTrack] = useState(0);
  const [ffmpegAvailable, setFfmpegAvailable] = useState(false);
  const [usingRemuxStream, setUsingRemuxStream] = useState(false);

  const [imageZoom, setImageZoom] = useState(100);
  const [structuredLoading, setStructuredLoading] = useState(false);
  const [structuredError, setStructuredError] = useState('');
  const [structuredData, setStructuredData] = useState(null);
  const [activeSheetIdx, setActiveSheetIdx] = useState(0);
  const [activeSlideIdx, setActiveSlideIdx] = useState(0);

  const mode = file ? resolvePreviewMode(file) : 'unsupported';
  const publicBearerUrl = resolvePublicDownloadUrl(file);
  const inlineStreamUrl = publicBearerUrl ? `${publicBearerUrl}?inline=1` : '';

  // Close on Escape key
  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [onClose]);

  // Probe video audio tracks (both native HTMLMediaElement.audioTracks & backend ffprobe)
  useEffect(() => {
    if (!file || mode !== 'video') return;
    let cancelled = false;
    setAudioTracks([]);
    setSelectedAudioTrack(0);
    setUsingRemuxStream(false);

    (async () => {
      try {
        const res = await api.getFileMediaTracks(file.message_id, file.chat_id);
        if (cancelled) return;
        if (res.tracks && res.tracks.length > 0) {
          setAudioTracks(res.tracks);
        }
        setFfmpegAvailable(Boolean(res.ffmpeg_available));
      } catch {
        // Fallback to native browser audioTracks onloadedmetadata
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [file, mode]);

  // Fetch structured preview data for Excel, Word, PowerPoint, Text, JSON, Code
  useEffect(() => {
    if (!file || mode !== 'structured') return;
    let cancelled = false;
    setStructuredLoading(true);
    setStructuredError('');
    setStructuredData(null);
    setActiveSheetIdx(0);
    setActiveSlideIdx(0);

    (async () => {
      try {
        const data = await api.getFileStructuredPreview(file.message_id, file.chat_id);
        if (!cancelled) {
          setStructuredData(data);
        }
      } catch (err) {
        if (!cancelled) {
          setStructuredError(err.message || 'Could not load file preview.');
        }
      } finally {
        if (!cancelled) {
          setStructuredLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [file, mode]);

  if (!file) return null;

  const handleVideoLoadedMetadata = () => {
    const vid = videoRef.current;
    if (!vid) return;
    vid.playbackRate = playbackSpeed;

    // If backend ffprobe didn't populate audioTracks, inspect native HTMLMediaElement.audioTracks
    if (audioTracks.length === 0 && vid.audioTracks && vid.audioTracks.length > 0) {
      const detected = [];
      for (let i = 0; i < vid.audioTracks.length; i += 1) {
        const t = vid.audioTracks[i];
        detected.push({
          track_index: i,
          language: t.language || 'und',
          title: t.label || `Audio Track ${i + 1}`,
          label: `Track ${i + 1}: ${t.label || 'Audio'} (${(t.language || 'und').toUpperCase()})`,
        });
      }
      setAudioTracks(detected);
    }
  };

  const handleAudioTrackChange = (newTrackIndex) => {
    const idx = Number(newTrackIndex);
    setSelectedAudioTrack(idx);
    const vid = videoRef.current;

    // 1. Try native browser HTMLMediaElement.audioTracks API first
    if (vid && vid.audioTracks && vid.audioTracks.length > 1) {
      for (let i = 0; i < vid.audioTracks.length; i += 1) {
        vid.audioTracks[i].enabled = i === idx;
      }
      return;
    }

    // 2. Otherwise use server-side ffmpeg live audio-track remux stream
    if (ffmpegAvailable) {
      setUsingRemuxStream(idx > 0);
    }
  };

  const handleSpeedChange = (newSpeed) => {
    const spd = Number(newSpeed);
    setPlaybackSpeed(spd);
    if (videoRef.current) {
      videoRef.current.playbackRate = spd;
    }
  };

  const videoSourceUrl =
    usingRemuxStream && ffmpegAvailable
      ? `/api/files/${file.message_id}/stream-track?track=${selectedAudioTrack}&chat_id=${file.chat_id || ''}`
      : inlineStreamUrl;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center glass-backdrop p-2 sm:p-5"
      role="dialog"
      aria-modal="true"
      aria-labelledby="file-preview-modal-title"
    >
      <div className="glass-modal rounded-3xl max-w-6xl w-full h-[90dvh] flex flex-col overflow-hidden">
        {/* Modal Header */}
        <div className="px-4 sm:px-6 py-3.5 border-b border-white/50 dark:border-white/15 flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <FileThumbnail file={file} sizeClass="w-10 h-10" />
            <div className="min-w-0">
              <h2
                id="file-preview-modal-title"
                className="text-sm sm:text-base font-bold text-slate-900 dark:text-white truncate"
                title={file.display_filename}
              >
                {file.display_filename}
              </h2>
              <p className="text-xs text-slate-600 dark:text-slate-300 truncate">
                {formatBytes(file.size)} &bull; {file.mime_type}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <a
              href={publicBearerUrl}
              download={file.display_filename}
              onClick={() => onDownloadAndCopyLink(file, publicBearerUrl)}
              className="p-2.5 rounded-xl bg-gradient-to-r from-sky-500 to-indigo-600 hover:from-sky-400 hover:to-indigo-500 text-white shadow-md shadow-sky-500/20 transition-all"
              title="Download file & copy direct link"
              aria-label={`Download ${file.display_filename}`}
            >
              <IconDownload className="w-4 h-4" />
            </a>
            <button
              type="button"
              onClick={onClose}
              className="p-2.5 rounded-xl glass-input hover:bg-white dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200"
              aria-label="Close preview"
              title="Close preview (Esc)"
            >
              <IconX className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Preview Body */}
        <div className="flex-1 min-h-0 overflow-hidden flex flex-col bg-white/30 dark:bg-slate-950/40">
          {/* 1. PDF Preview */}
          {mode === 'pdf' && (
            <iframe
              src={inlineStreamUrl}
              title={file.display_filename}
              className="w-full h-full border-0"
            />
          )}

          {/* 2. Video Streaming Player with Audio Track Switcher & Speed Control */}
          {mode === 'video' && (
            <div className="flex-1 flex flex-col min-h-0">
              <div className="px-4 sm:px-6 py-2.5 bg-black/30 border-b border-white/10 flex flex-wrap items-center justify-between gap-3 text-xs text-slate-200">
                <div className="flex flex-wrap items-center gap-3">
                  <div className="flex items-center gap-2">
                    <label htmlFor="audio-track-select" className="font-semibold text-sky-300">
                      Audio Track:
                    </label>
                    <select
                      id="audio-track-select"
                      value={selectedAudioTrack}
                      onChange={(e) => handleAudioTrackChange(e.target.value)}
                      className="rounded-lg bg-slate-900/90 border border-white/20 px-2.5 py-1 text-xs text-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                    >
                      {audioTracks.length > 0 ? (
                        audioTracks.map((t) => (
                          <option key={t.track_index} value={t.track_index}>
                            {t.label}
                          </option>
                        ))
                      ) : (
                        <option value={0}>Track 1: Default Audio Stream</option>
                      )}
                    </select>
                  </div>

                  <div className="flex items-center gap-2">
                    <label htmlFor="video-speed-select" className="font-semibold text-slate-300">
                      Speed:
                    </label>
                    <select
                      id="video-speed-select"
                      value={playbackSpeed}
                      onChange={(e) => handleSpeedChange(e.target.value)}
                      className="rounded-lg bg-slate-900/90 border border-white/20 px-2 py-1 text-xs text-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                    >
                      {[0.5, 0.75, 1, 1.25, 1.5, 1.75, 2].map((spd) => (
                        <option key={spd} value={spd}>
                          {spd}x
                        </option>
                      ))}
                    </select>
                  </div>
                </div>

                <span className="text-[11px] text-slate-400">
                  HTTP 206 Byte-Range Direct Stream
                </span>
              </div>

              <div className="flex-1 bg-black flex items-center justify-center min-h-0 p-2">
                <video
                  ref={videoRef}
                  key={videoSourceUrl}
                  src={videoSourceUrl}
                  controls
                  autoPlay
                  playsInline
                  onLoadedMetadata={handleVideoLoadedMetadata}
                  className="max-w-full max-h-full rounded-xl shadow-2xl"
                >
                  Your browser does not support HTML5 video streaming.
                </video>
              </div>
            </div>
          )}

          {/* 3. Audio Streaming Player */}
          {mode === 'audio' && (
            <div className="flex-1 flex flex-col items-center justify-center p-8 text-center">
              <div className="glass-card rounded-3xl p-8 max-w-lg w-full space-y-6">
                <div className="mx-auto w-20 h-20 rounded-3xl bg-gradient-to-br from-pink-500 to-indigo-600 flex items-center justify-center text-white shadow-xl">
                  <FileThumbnail file={file} sizeClass="w-16 h-16" />
                </div>
                <div>
                  <h3 className="text-base font-bold text-slate-900 dark:text-white break-words">
                    {file.display_filename}
                  </h3>
                  {file.caption && (
                    <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">{file.caption}</p>
                  )}
                </div>
                <audio
                  src={inlineStreamUrl}
                  controls
                  autoPlay
                  className="w-full"
                />
              </div>
            </div>
          )}

          {/* 4. Interactive Image Viewer */}
          {mode === 'image' && (
            <div className="flex-1 flex flex-col min-h-0">
              <div className="px-4 py-2 border-b border-white/30 dark:border-white/10 flex items-center justify-center gap-2 text-xs">
                <button
                  type="button"
                  onClick={() => setImageZoom((z) => Math.max(25, z - 25))}
                  className="px-2.5 py-1 rounded-lg glass-input font-semibold"
                >
                  &minus; Zoom Out
                </button>
                <span className="font-mono font-bold px-2">{imageZoom}%</span>
                <button
                  type="button"
                  onClick={() => setImageZoom((z) => Math.min(300, z + 25))}
                  className="px-2.5 py-1 rounded-lg glass-input font-semibold"
                >
                  + Zoom In
                </button>
                <button
                  type="button"
                  onClick={() => setImageZoom(100)}
                  className="px-2.5 py-1 rounded-lg glass-input"
                >
                  Reset
                </button>
              </div>
              <div className="flex-1 overflow-auto flex items-center justify-center p-4">
                <img
                  src={inlineStreamUrl}
                  alt={file.display_filename}
                  style={{ transform: `scale(${imageZoom / 100})`, transformOrigin: 'center center' }}
                  className="max-w-full max-h-full object-contain transition-transform duration-150 rounded-xl shadow-lg"
                />
              </div>
            </div>
          )}

          {/* 5. Structured Preview: Excel/CSV, Word, PowerPoint, Text/JSON/Code */}
          {mode === 'structured' && (
            <div className="flex-1 flex flex-col min-h-0">
              {structuredLoading ? (
                <div className="flex-1 flex items-center justify-center p-8">
                  <div className="glass-card px-6 py-4 rounded-2xl flex items-center gap-3 text-sm font-semibold">
                    <span className="w-5 h-5 rounded-full border-2 border-sky-500 border-t-transparent animate-spin" />
                    <span>Streaming &amp; rendering preview from Telegram...</span>
                  </div>
                </div>
              ) : structuredError ? (
                <div className="flex-1 flex flex-col items-center justify-center p-8 text-center">
                  <div className="glass-card rounded-3xl p-6 max-w-md space-y-4">
                    <p className="text-sm text-rose-600 dark:text-rose-400 font-medium">
                      {structuredError}
                    </p>
                    <a
                      href={publicBearerUrl}
                      download={file.display_filename}
                      className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-sky-600 text-white text-sm font-semibold"
                    >
                      <IconDownload className="w-4 h-4" />
                      <span>Download File</span>
                    </a>
                  </div>
                </div>
              ) : structuredData?.preview_type === 'spreadsheet' ? (
                /* Excel / CSV Multi-Sheet Table Viewer */
                <div className="flex-1 flex flex-col min-h-0">
                  {structuredData.sheets?.length > 1 && (
                    <div className="px-4 py-2 border-b border-white/40 dark:border-white/10 flex items-center gap-1.5 overflow-x-auto shrink-0">
                      {structuredData.sheets.map((sheet, idx) => (
                        <button
                          key={sheet.name}
                          type="button"
                          onClick={() => setActiveSheetIdx(idx)}
                          className={`px-3 py-1.5 rounded-xl text-xs font-bold transition-all ${
                            activeSheetIdx === idx
                              ? 'bg-emerald-600 text-white shadow-xs'
                              : 'glass-input hover:bg-white/80 dark:hover:bg-slate-800'
                          }`}
                        >
                          {sheet.name}
                        </button>
                      ))}
                    </div>
                  )}
                  <div className="flex-1 overflow-auto p-4">
                    {structuredData.sheets?.[activeSheetIdx]?.rows?.length ? (
                      <div className="glass-card rounded-2xl overflow-hidden">
                        <table className="w-full border-collapse text-left text-xs sm:text-sm">
                          <thead>
                            <tr className="bg-emerald-500/15 dark:bg-emerald-500/20 border-b border-white/40 dark:border-white/10">
                              {structuredData.sheets[activeSheetIdx].rows[0].map((cell, cIdx) => (
                                <th
                                  key={cIdx}
                                  className="px-3.5 py-2.5 font-bold text-slate-900 dark:text-white border-r border-white/30 dark:border-white/10 last:border-r-0 whitespace-nowrap"
                                >
                                  {cell || `Col ${cIdx + 1}`}
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-white/30 dark:divide-white/10">
                            {structuredData.sheets[activeSheetIdx].rows.slice(1).map((row, rIdx) => (
                              <tr key={rIdx} className="hover:bg-white/40 dark:hover:bg-white/5">
                                {row.map((cell, cIdx) => (
                                  <td
                                    key={cIdx}
                                    className="px-3.5 py-2 text-slate-800 dark:text-slate-200 border-r border-white/20 dark:border-white/5 last:border-r-0 whitespace-nowrap"
                                  >
                                    {cell}
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ) : (
                      <p className="text-center py-12 text-sm text-slate-500">This sheet is empty.</p>
                    )}
                  </div>
                </div>
              ) : structuredData?.preview_type === 'word' ? (
                /* Word (.docx) Document Reader */
                <div className="flex-1 overflow-y-auto p-4 sm:p-8">
                  <div className="glass-card rounded-3xl max-w-3xl mx-auto p-6 sm:p-10 space-y-4">
                    {structuredData.paragraphs?.map((p, idx) => {
                      const isHeading = p.style?.includes('heading') || p.style?.includes('title');
                      return (
                        <p
                          key={idx}
                          className={
                            isHeading
                              ? 'text-lg sm:text-xl font-bold text-slate-900 dark:text-white pt-2'
                              : 'text-sm sm:text-base text-slate-800 dark:text-slate-200 leading-relaxed'
                          }
                        >
                          {p.text}
                        </p>
                      );
                    })}
                    {structuredData.tables?.map((tbl, tIdx) => (
                      <div key={tIdx} className="overflow-x-auto my-4 rounded-xl border border-white/40 dark:border-white/15">
                        <table className="w-full text-xs sm:text-sm border-collapse">
                          <tbody className="divide-y divide-white/30 dark:divide-white/10">
                            {tbl.map((row, rIdx) => (
                              <tr key={rIdx} className={rIdx === 0 ? 'font-bold bg-sky-500/10' : ''}>
                                {row.map((cell, cIdx) => (
                                  <td key={cIdx} className="px-3 py-2 border-r border-white/20 dark:border-white/10 last:border-r-0">
                                    {cell}
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    ))}
                  </div>
                </div>
              ) : structuredData?.preview_type === 'presentation' ? (
                /* PowerPoint (.pptx) Slide Deck Viewer */
                <div className="flex-1 flex flex-col md:flex-row min-h-0">
                  <div className="md:w-64 border-b md:border-b-0 md:border-r border-white/40 dark:border-white/10 overflow-y-auto p-3 space-y-2 shrink-0">
                    {structuredData.slides?.map((s, idx) => (
                      <button
                        key={s.slide_number}
                        type="button"
                        onClick={() => setActiveSlideIdx(idx)}
                        className={`w-full text-left p-3 rounded-2xl text-xs transition-all ${
                          activeSlideIdx === idx
                            ? 'bg-orange-500/20 border border-orange-400/50 font-bold text-orange-950 dark:text-orange-100'
                            : 'glass-input hover:bg-white/70 dark:hover:bg-slate-800'
                        }`}
                      >
                        <div className="text-[10px] uppercase tracking-wider opacity-70">
                          Slide {s.slide_number}
                        </div>
                        <div className="truncate font-semibold mt-0.5">{s.title}</div>
                      </button>
                    ))}
                  </div>
                  <div className="flex-1 overflow-y-auto p-6 sm:p-10 flex items-center justify-center">
                    {structuredData.slides?.[activeSlideIdx] ? (
                      <div className="glass-card rounded-3xl max-w-3xl w-full p-8 sm:p-12 space-y-6">
                        <div className="text-xs font-bold uppercase tracking-widest text-orange-500">
                          Slide {structuredData.slides[activeSlideIdx].slide_number} of{' '}
                          {structuredData.slides.length}
                        </div>
                        <h3 className="text-xl sm:text-2xl font-bold text-slate-900 dark:text-white">
                          {structuredData.slides[activeSlideIdx].title}
                        </h3>
                        <div className="space-y-3 text-sm sm:text-base text-slate-700 dark:text-slate-200 leading-relaxed whitespace-pre-line">
                          {structuredData.slides[activeSlideIdx].blocks?.map((b, bIdx) => (
                            <p key={bIdx}>{b}</p>
                          ))}
                        </div>
                      </div>
                    ) : (
                      <p className="text-sm text-slate-500">No slides found in presentation.</p>
                    )}
                  </div>
                </div>
              ) : (
                /* Text / JSON / Code Viewer */
                <div className="flex-1 overflow-auto p-4 sm:p-6">
                  <pre className="glass-card rounded-2xl p-5 text-xs sm:text-sm font-mono text-slate-800 dark:text-slate-100 overflow-x-auto leading-relaxed whitespace-pre-wrap break-words">
                    {structuredData?.content || ''}
                  </pre>
                </div>
              )}
            </div>
          )}

          {/* 6. Fallback for Binary Archives */}
          {mode === 'unsupported' && (
            <div className="flex-1 flex flex-col items-center justify-center p-8 text-center">
              <div className="glass-card rounded-3xl p-8 max-w-md space-y-4">
                <div className="mx-auto flex justify-center">
                  <FileThumbnail file={file} sizeClass="w-16 h-16" />
                </div>
                <h3 className="text-base font-bold text-slate-900 dark:text-white break-words">
                  {file.display_filename}
                </h3>
                <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-300">
                  This archive or binary format ({file.mime_type}) cannot be rendered inline. Click below to download it directly.
                </p>
                <a
                  href={publicBearerUrl}
                  download={file.display_filename}
                  onClick={() => onDownloadAndCopyLink(file, publicBearerUrl)}
                  className="inline-flex items-center justify-center gap-2 px-5 py-2.5 rounded-xl bg-gradient-to-r from-sky-500 to-indigo-600 text-white text-sm font-semibold shadow-md"
                >
                  <IconDownload className="w-4 h-4" />
                  <span>Download ({formatBytes(file.size)})</span>
                </a>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
