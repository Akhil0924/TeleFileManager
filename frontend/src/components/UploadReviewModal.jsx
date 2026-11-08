import React, { useState } from 'react';
import { formatBytes, normalizeFilenameDots, truncateTelegramFilename } from '../utils/format.js';
import {
  IconBroadcast,
  IconGripVertical,
  IconPlus,
  IconTrash,
  IconUpload,
  IconX,
} from './Icons.jsx';

async function convertImageToJpegBlob(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('Could not read thumbnail image file.'));
    reader.onload = () => {
      const img = new Image();
      img.onerror = () => reject(new Error('Invalid image file selected for thumbnail.'));
      img.onload = () => {
        const maxDim = 320;
        let { width, height } = img;
        if (width > maxDim || height > maxDim) {
          if (width >= height) {
            height = Math.max(1, Math.round((height * maxDim) / width));
            width = maxDim;
          } else {
            width = Math.max(1, Math.round((width * maxDim) / height));
            height = maxDim;
          }
        }
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        ctx.fillStyle = '#000000';
        ctx.fillRect(0, 0, width, height);
        ctx.drawImage(img, 0, 0, width, height);
        canvas.toBlob(
          (blob) => {
            if (!blob) {
              reject(new Error('Failed to encode JPEG thumbnail.'));
              return;
            }
            resolve({
              blob,
              previewUrl: canvas.toDataURL('image/jpeg', 0.85),
            });
          },
          'image/jpeg',
          0.85
        );
      };
      img.src = reader.result;
    };
    reader.readAsDataURL(file);
  });
}

function createInitialQueueItem(file, index) {
  const dotName = normalizeFilenameDots(file.name);
  return {
    id: `${file.name}-${file.size}-${index}-${Math.random().toString(36).slice(2, 7)}`,
    file,
    customFilename: dotName,
    caption: dotName,
    captionTouched: false,
    thumbnailBlob: null,
    thumbnailPreview: null,
  };
}

export default function UploadReviewModal({
  isOpen,
  initialFiles,
  topics,
  defaultTopicId,
  isChannelMode,
  chatTitle,
  onCancel,
  onConfirmUpload,
}) {
  const [targetTopicId, setTargetTopicId] = useState(() => Number(defaultTopicId) || 1);
  const [queueItems, setQueueItems] = useState(() =>
    (initialFiles || []).map((file, index) => createInitialQueueItem(file, index))
  );
  const [draggedIndex, setDraggedIndex] = useState(null);
  const [dragOverIndex, setDragOverIndex] = useState(null);
  const [thumbError, setThumbError] = useState('');

  if (!isOpen) return null;

  const totalBatchSize = queueItems.reduce((acc, item) => acc + (item.file?.size || 0), 0);

  const moveItem = (fromIndex, toIndex) => {
    if (
      fromIndex === toIndex ||
      fromIndex < 0 ||
      toIndex < 0 ||
      fromIndex >= queueItems.length ||
      toIndex >= queueItems.length
    ) {
      return;
    }
    setQueueItems((prev) => {
      const next = [...prev];
      const [moved] = next.splice(fromIndex, 1);
      next.splice(toIndex, 0, moved);
      return next;
    });
  };

  const handleFilenameChange = (index, rawVal) => {
    const dotVal = rawVal.replace(/\s+/g, '.');
    setQueueItems((prev) =>
      prev.map((item, idx) => {
        if (idx !== index) return item;
        return {
          ...item,
          customFilename: dotVal,
          caption: item.captionTouched ? item.caption : dotVal,
        };
      })
    );
  };

  const handleCaptionChange = (index, rawCaption) => {
    setQueueItems((prev) =>
      prev.map((item, idx) =>
        idx === index
          ? {
              ...item,
              caption: rawCaption,
              captionTouched: Boolean(rawCaption.trim()),
            }
          : item
      )
    );
  };

  const updateItemField = (index, field, value) => {
    setQueueItems((prev) =>
      prev.map((item, idx) => (idx === index ? { ...item, [field]: value } : item))
    );
  };

  const removeItem = (index) => {
    setQueueItems((prev) => prev.filter((_, idx) => idx !== index));
  };

  const handleAddMoreFiles = (e) => {
    const added = Array.from(e.target.files || []);
    if (!added.length) return;
    setQueueItems((prev) => [
      ...prev,
      ...added.map((file, idx) => createInitialQueueItem(file, prev.length + idx)),
    ]);
    e.target.value = '';
  };

  const handleThumbnailSelect = async (index, e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setThumbError('');
    try {
      const { blob, previewUrl } = await convertImageToJpegBlob(file);
      setQueueItems((prev) =>
        prev.map((item, idx) =>
          idx === index
            ? { ...item, thumbnailBlob: blob, thumbnailPreview: previewUrl }
            : item
        )
      );
    } catch (err) {
      setThumbError(err.message || 'Could not process thumbnail.');
    }
  };

  const handleStartUpload = (e) => {
    e.preventDefault();
    if (queueItems.length === 0) return;
    const normalizedItems = queueItems.map((item) => {
      const dotName = normalizeFilenameDots(item.customFilename || item.file.name);
      return {
        ...item,
        customFilename: dotName,
        caption: (item.caption || '').trim() || dotName,
      };
    });
    onConfirmUpload({
      topicId: isChannelMode ? 1 : Number(targetTopicId) || 1,
      reviewedItems: normalizedItems,
    });
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center glass-backdrop p-3 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-labelledby="upload-review-dialog-title"
    >
      <div className="glass-modal rounded-3xl max-w-4xl w-full max-h-[92dvh] flex flex-col overflow-hidden">
        {/* Modal Header */}
        <div className="px-5 sm:px-6 py-4 border-b border-white/50 dark:border-white/10 flex items-center justify-between gap-4">
          <div>
            <h2 id="upload-review-dialog-title" className="text-lg sm:text-xl font-bold text-slate-900 dark:text-white">
              {isChannelMode ? 'Publish Broadcast Files to Channel' : 'Review & Order Upload Queue'}
            </h2>
            <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-300 mt-0.5">
              Spaces in filenames are converted to dots (<code className="font-mono">.</code>) and used as the default caption. Telegram receives the first 60 characters of the filename.
            </p>
          </div>
          <button
            type="button"
            onClick={onCancel}
            className="p-2 rounded-xl text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
            aria-label="Cancel upload review"
          >
            <IconX className="w-5 h-5" />
          </button>
        </div>

        {/* Target Destination Controls */}
        <div className="px-5 sm:px-6 py-3.5 bg-white/40 dark:bg-slate-950/40 border-b border-white/50 dark:border-white/10 flex flex-wrap items-center justify-between gap-3">
          {isChannelMode ? (
            <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-xl bg-purple-500/15 border border-purple-400/30 text-purple-800 dark:text-purple-200 text-xs sm:text-sm font-semibold">
              <IconBroadcast className="w-4 h-4" />
              <span>Destination Channel: {chatTitle}</span>
            </div>
          ) : (
            <div className="flex items-center gap-2.5">
              <label
                htmlFor="upload-target-topic"
                className="text-xs sm:text-sm font-semibold text-slate-700 dark:text-slate-200"
              >
                Destination Folder:
              </label>
              <select
                id="upload-target-topic"
                value={targetTopicId}
                onChange={(e) => setTargetTopicId(Number(e.target.value))}
                className="glass-input rounded-xl px-3.5 py-2 text-sm font-medium"
              >
                {topics.map((t) => (
                  <option key={t.topic_id} value={t.topic_id} className="bg-white dark:bg-slate-900">
                    {t.title} (#{t.topic_id})
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="flex items-center gap-3">
            <span className="text-sm text-slate-600 dark:text-slate-300">
              <strong>{queueItems.length}</strong> {queueItems.length === 1 ? 'file' : 'files'} &bull;{' '}
              <strong>{formatBytes(totalBatchSize)}</strong>
            </span>
            <label className="cursor-pointer inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl glass-surface hover:bg-white/90 dark:hover:bg-slate-800 text-xs sm:text-sm font-semibold text-slate-800 dark:text-slate-100">
              <IconPlus className="w-4 h-4" />
              <span>Add Files</span>
              <input type="file" multiple onChange={handleAddMoreFiles} className="sr-only" />
            </label>
          </div>
        </div>

        {thumbError && (
          <div className="mx-6 mt-3 rounded-xl bg-rose-500/15 border border-rose-500/30 px-4 py-2.5 text-sm text-rose-700 dark:text-rose-300">
            {thumbError}
          </div>
        )}

        {/* Reorderable Queue Items */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-3.5">
          {queueItems.length === 0 ? (
            <div className="text-center py-12 text-base text-slate-500 dark:text-slate-400">
              No files remaining in the upload queue. Add files above or close this dialog.
            </div>
          ) : (
            queueItems.map((item, idx) => {
              const isDragging = draggedIndex === idx;
              const isDragOver = dragOverIndex === idx;
              const tgPreview60 = truncateTelegramFilename(item.customFilename || item.file.name, 60);

              return (
                <div
                  key={item.id}
                  draggable
                  onDragStart={(e) => {
                    setDraggedIndex(idx);
                    e.dataTransfer.effectAllowed = 'move';
                  }}
                  onDragOver={(e) => {
                    e.preventDefault();
                    e.dataTransfer.dropEffect = 'move';
                    if (dragOverIndex !== idx) setDragOverIndex(idx);
                  }}
                  onDragEnd={() => {
                    setDraggedIndex(null);
                    setDragOverIndex(null);
                  }}
                  onDrop={(e) => {
                    e.preventDefault();
                    if (draggedIndex !== null && draggedIndex !== idx) {
                      moveItem(draggedIndex, idx);
                    }
                    setDraggedIndex(null);
                    setDragOverIndex(null);
                  }}
                  className={`glass-card rounded-2xl p-4 transition-all ${
                    isDragging
                      ? 'opacity-50 border-sky-400'
                      : isDragOver
                        ? 'border-sky-500 ring-2 ring-sky-500/40'
                        : ''
                  }`}
                >
                  <div className="flex items-start gap-3.5">
                    <div className="flex flex-col items-center gap-1.5 pt-1 shrink-0">
                      <span
                        className="inline-flex items-center justify-center w-7 h-7 rounded-full bg-gradient-to-br from-sky-500 to-indigo-600 text-white text-xs font-bold shadow-xs"
                        title={`Queue Position #${idx + 1}`}
                      >
                        {idx + 1}
                      </span>
                      <div
                        className="cursor-grab active:cursor-grabbing text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 p-1"
                        title="Drag to reorder queue position"
                      >
                        <IconGripVertical className="w-4 h-4" />
                      </div>
                      <div className="flex flex-col gap-1">
                        <button
                          type="button"
                          disabled={idx === 0}
                          onClick={() => moveItem(idx, idx - 1)}
                          className="text-xs px-2 py-0.5 rounded-lg bg-white/70 dark:bg-slate-800 disabled:opacity-30"
                        >
                          &uarr;
                        </button>
                        <button
                          type="button"
                          disabled={idx === queueItems.length - 1}
                          onClick={() => moveItem(idx, idx + 1)}
                          className="text-xs px-2 py-0.5 rounded-lg bg-white/70 dark:bg-slate-800 disabled:opacity-30"
                        >
                          &darr;
                        </button>
                      </div>
                    </div>

                    <div className="flex-1 grid grid-cols-1 md:grid-cols-2 gap-4 min-w-0">
                      <div>
                        <label
                          htmlFor={`custom-name-${item.id}`}
                          className="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200 mb-1.5"
                        >
                          Filename (Spaces &rarr; Dots)
                        </label>
                        <input
                          id={`custom-name-${item.id}`}
                          type="text"
                          value={item.customFilename}
                          onChange={(e) => handleFilenameChange(idx, e.target.value)}
                          className="w-full glass-input rounded-xl px-3.5 py-2 text-sm"
                        />
                        <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
                          <span className="font-semibold text-slate-700 dark:text-slate-200">
                            {formatBytes(item.file.size)}
                          </span>
                          <span>&bull;</span>
                          <span className="truncate" title={tgPreview60}>
                            TG param ({tgPreview60.length}/60 chars): <code className="font-mono">{tgPreview60}</code>
                          </span>
                        </div>
                      </div>

                      <div>
                        <label
                          htmlFor={`caption-${item.id}`}
                          className="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-200 mb-1.5"
                        >
                          Caption (Defaults to Filename)
                        </label>
                        <input
                          id={`caption-${item.id}`}
                          type="text"
                          value={item.caption}
                          onChange={(e) => handleCaptionChange(idx, e.target.value)}
                          placeholder={normalizeFilenameDots(item.customFilename || item.file.name)}
                          className="w-full glass-input rounded-xl px-3.5 py-2 text-sm"
                        />

                        <div className="mt-2 flex items-center gap-2">
                          {item.thumbnailPreview ? (
                            <div className="flex items-center gap-2.5 bg-white/60 dark:bg-slate-800/80 px-2.5 py-1 rounded-xl border border-white/50 dark:border-white/10">
                              <img
                                src={item.thumbnailPreview}
                                alt="JPEG Thumbnail preview"
                                className="w-7 h-7 object-cover rounded-lg"
                              />
                              <span className="text-xs text-emerald-600 dark:text-emerald-400 font-semibold">
                                Custom JPEG Thumb
                              </span>
                              <button
                                type="button"
                                onClick={() => {
                                  updateItemField(idx, 'thumbnailBlob', null);
                                  updateItemField(idx, 'thumbnailPreview', null);
                                }}
                                className="text-xs text-rose-500 font-semibold hover:underline ml-1"
                              >
                                Remove
                              </button>
                            </div>
                          ) : (
                            <label className="cursor-pointer inline-flex items-center gap-1.5 text-xs font-semibold text-sky-600 dark:text-sky-400 hover:underline">
                              <span>+ Attach optional JPEG thumbnail</span>
                              <input
                                type="file"
                                accept="image/jpeg,image/png,image/webp"
                                onChange={(e) => handleThumbnailSelect(idx, e)}
                                className="sr-only"
                              />
                            </label>
                          )}
                        </div>
                      </div>
                    </div>

                    <button
                      type="button"
                      onClick={() => removeItem(idx)}
                      className="p-2 rounded-xl text-slate-400 hover:text-rose-600 hover:bg-rose-500/15"
                      title="Remove from queue"
                    >
                      <IconTrash className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>

        {/* Footer Actions */}
        <div className="px-5 sm:px-6 py-4 border-t border-white/50 dark:border-white/10 flex flex-wrap items-center justify-between gap-3">
          <p className="text-xs sm:text-sm text-slate-600 dark:text-slate-300">
            Uploads run asynchronously in the right-hand Upload Tasks panel and can be cancelled anytime.
          </p>
          <div className="flex items-center gap-2.5 ml-auto">
            <button
              type="button"
              onClick={onCancel}
              className="px-4 py-2.5 rounded-xl text-sm font-semibold text-slate-700 dark:text-slate-300"
            >
              Cancel
            </button>
            <button
              type="button"
              disabled={queueItems.length === 0}
              onClick={handleStartUpload}
              className={`inline-flex items-center gap-2 px-5 py-2.5 rounded-xl text-white text-sm font-semibold shadow-lg transition-all ${
                isChannelMode
                  ? 'bg-gradient-to-r from-purple-600 to-indigo-600 hover:from-purple-500 hover:to-indigo-500 shadow-purple-500/25'
                  : 'bg-gradient-to-r from-sky-500 to-indigo-600 hover:from-sky-400 hover:to-indigo-500 shadow-sky-500/25'
              }`}
            >
              {isChannelMode ? <IconBroadcast className="w-4 h-4" /> : <IconUpload className="w-4 h-4" />}
              <span>{isChannelMode ? `Publish (${queueItems.length})` : `Start Upload (${queueItems.length})`}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
