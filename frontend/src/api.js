/**
 * API client for communicating with the TeleUpload aiohttp backend.
 * Includes structured file preview and multi-audio-track endpoints.
 */

import { normalizeFilenameDots } from './utils/format.js';

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    credentials: 'include',
    headers: {
      ...(options.body && !(options.body instanceof FormData)
        ? { 'Content-Type': 'application/json' }
        : {}),
      ...(options.headers || {}),
    },
    ...options,
  });

  let data = null;
  const contentType = response.headers.get('content-type') || '';
  if (contentType.includes('application/json')) {
    data = await response.json();
  } else {
    const text = await response.text();
    data = { error: text || response.statusText };
  }

  if (!response.ok) {
    const err = new Error(data?.error || `Request failed with status ${response.status}`);
    err.status = response.status;
    err.payload = data;
    throw err;
  }

  return data;
}

export const api = {
  getSession() {
    return requestJson('/api/auth/session');
  },

  login(password) {
    return requestJson('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ password }),
    });
  },

  logout() {
    return requestJson('/api/auth/logout', {
      method: 'POST',
    });
  },

  listChats() {
    return requestJson('/api/chats');
  },

  addChat(chatIdentifier) {
    return requestJson('/api/chats', {
      method: 'POST',
      body: JSON.stringify({ chat_id: String(chatIdentifier).trim() }),
    });
  },

  deleteChat(chatId) {
    return requestJson(`/api/chats/${encodeURIComponent(chatId)}`, {
      method: 'DELETE',
    });
  },

  getStatus(chatId = null) {
    const qs = chatId ? `?chat_id=${encodeURIComponent(chatId)}` : '';
    return requestJson(`/api/status${qs}`);
  },

  triggerSync(chatId = null) {
    return requestJson('/api/sync', {
      method: 'POST',
      body: JSON.stringify({ chat_id: chatId }),
    });
  },

  listTopics(chatId = null) {
    const qs = chatId ? `?chat_id=${encodeURIComponent(chatId)}` : '';
    return requestJson(`/api/topics${qs}`);
  },

  createTopic(title, iconColor = null, chatId = null) {
    return requestJson('/api/topics', {
      method: 'POST',
      body: JSON.stringify({ title, icon_color: iconColor, chat_id: chatId }),
    });
  },

  renameTopic(topicId, title, chatId = null) {
    return requestJson(`/api/topics/${encodeURIComponent(topicId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ title, chat_id: chatId }),
    });
  },

  deleteTopic(topicId, chatId = null) {
    const qs = chatId ? `?chat_id=${encodeURIComponent(chatId)}` : '';
    return requestJson(`/api/topics/${encodeURIComponent(topicId)}${qs}`, {
      method: 'DELETE',
    });
  },

  listFiles({
    chatId = null,
    topicId = null,
    search = '',
    fileKind = '',
    sortBy = 'date',
    sortDir = 'desc',
    limit = 40,
    offset = 0,
  } = {}) {
    const params = new URLSearchParams();
    if (chatId !== null && chatId !== undefined) {
      params.set('chat_id', String(chatId));
    }
    if (topicId !== null && topicId !== undefined && topicId !== 'all') {
      params.set('topic_id', String(topicId));
    }
    if (search) params.set('search', search);
    if (fileKind && fileKind !== 'all') params.set('file_kind', fileKind);
    params.set('sort_by', sortBy);
    params.set('sort_dir', sortDir);
    params.set('limit', String(limit));
    params.set('offset', String(offset));
    return requestJson(`/api/files?${params.toString()}`);
  },

  getFileStructuredPreview(messageId, chatId = null) {
    const qs = chatId ? `?chat_id=${encodeURIComponent(chatId)}` : '';
    return requestJson(`/api/files/${encodeURIComponent(messageId)}/preview${qs}`);
  },

  getFileMediaTracks(messageId, chatId = null) {
    const qs = chatId ? `?chat_id=${encodeURIComponent(chatId)}` : '';
    return requestJson(`/api/files/${encodeURIComponent(messageId)}/media-tracks${qs}`);
  },

  renameFile(messageId, customFilename, chatId = null) {
    return requestJson(`/api/files/${encodeURIComponent(messageId)}`, {
      method: 'PATCH',
      body: JSON.stringify({
        custom_filename: normalizeFilenameDots(customFilename),
        chat_id: chatId,
      }),
    });
  },

  deleteFile(messageId, chatId = null) {
    const qs = chatId ? `?chat_id=${encodeURIComponent(chatId)}` : '';
    return requestJson(`/api/files/${encodeURIComponent(messageId)}${qs}`, {
      method: 'DELETE',
    });
  },

  listUploads() {
    return requestJson('/api/uploads');
  },

  cancelUploadTask(itemId) {
    return requestJson(`/api/uploads/${encodeURIComponent(itemId)}`, {
      method: 'DELETE',
    });
  },

  cancelAllUploads() {
    return requestJson('/api/uploads/cancel-all', {
      method: 'POST',
    });
  },

  clearCompletedUploads() {
    return requestJson('/api/uploads/completed', {
      method: 'DELETE',
    });
  },

  uploadReviewedBatch({ chatId, topicId, reviewedItems, onStageProgress, onRegisterAbort }) {
    return new Promise((resolve, reject) => {
      const formData = new FormData();
      const metadataPayload = {
        chat_id: chatId || null,
        topic_id: Number(topicId) || 1,
        items: reviewedItems.map((item, idx) => {
          const dotName = normalizeFilenameDots(item.customFilename || item.file.name);
          const resolvedCaption = (item.caption || '').trim() || dotName;
          return {
            queue_position: idx + 1,
            topic_id: Number(topicId) || 1,
            custom_filename: dotName,
            caption: resolvedCaption,
            size: item.file.size,
          };
        }),
      };

      formData.append('metadata', JSON.stringify(metadataPayload));
      reviewedItems.forEach((item, idx) => {
        const dotName = normalizeFilenameDots(item.customFilename || item.file.name);
        formData.append(`file_${idx}`, item.file, dotName);
        if (item.thumbnailBlob) {
          formData.append(`thumb_${idx}`, item.thumbnailBlob, 'thumb.jpg');
        }
      });

      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/uploads', true);
      xhr.withCredentials = true;

      if (typeof onRegisterAbort === 'function') {
        onRegisterAbort(() => xhr.abort());
      }

      if (xhr.upload && typeof onStageProgress === 'function') {
        const startedAt = Date.now();
        xhr.upload.onprogress = (event) => {
          if (event.lengthComputable) {
            const elapsedSec = Math.max(0.1, (Date.now() - startedAt) / 1000);
            const speedBps = event.loaded / elapsedSec;
            const remainingBytes = Math.max(0, event.total - event.loaded);
            const etaSeconds = speedBps > 1 ? Math.round(remainingBytes / speedBps) : null;
            onStageProgress({
              loaded: event.loaded,
              total: event.total,
              percent: Math.min(100, Math.round((event.loaded / event.total) * 1000) / 10),
              speedBps,
              etaSeconds,
              elapsedSec,
            });
          }
        };
      }

      xhr.onload = () => {
        let parsed = null;
        try {
          parsed = JSON.parse(xhr.responseText);
        } catch {
          parsed = { error: xhr.statusText || 'Upload failed' };
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(parsed);
        } else {
          const err = new Error(parsed?.error || `Upload failed (HTTP ${xhr.status})`);
          err.status = xhr.status;
          reject(err);
        }
      };

      xhr.onabort = () => {
        const err = new Error('Upload staging cancelled by user.');
        err.aborted = true;
        reject(err);
      };

      xhr.onerror = () => {
        reject(new Error('Network error while uploading files to server.'));
      };

      xhr.send(formData);
    });
  },
};
