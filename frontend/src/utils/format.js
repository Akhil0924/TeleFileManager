/**
 * Formatting helpers for byte sizes, transfer speeds, durations, dates,
 * dot-normalized filenames, and alphanumeric public URLs.
 */

export function normalizeFilenameDots(filename) {
  const cleaned = String(filename || '').trim();
  if (!cleaned) return 'file';
  return cleaned.replace(/\s+/g, '.');
}

export function truncateTelegramFilename(filename, maxChars = 60) {
  const normalized = normalizeFilenameDots(filename);
  if (normalized.length <= maxChars) return normalized;
  return normalized.slice(0, maxChars);
}

export function formatBytes(bytes, decimals = 2) {
  const num = Number(bytes);
  if (!Number.isFinite(num) || num <= 0) return '0 B';
  const k = 1024;
  const dm = decimals < 0 ? 0 : decimals;
  const sizes = ['B', 'KB', 'MB', 'GB', 'TB'];
  const i = Math.min(sizes.length - 1, Math.floor(Math.log(num) / Math.log(k)));
  const val = num / Math.pow(k, i);
  return `${val.toFixed(i === 0 ? 0 : dm)} ${sizes[i]}`;
}

export function formatSpeed(bytesPerSecond) {
  const num = Number(bytesPerSecond);
  if (!Number.isFinite(num) || num <= 0) return '0 B/s';
  return `${formatBytes(num, 1)}/s`;
}

export function formatDuration(seconds) {
  if (
    seconds === null ||
    seconds === undefined ||
    !Number.isFinite(Number(seconds)) ||
    Number(seconds) < 0
  ) {
    return '--:--';
  }
  const totalSec = Math.round(Number(seconds));
  const hrs = Math.floor(totalSec / 3600);
  const mins = Math.floor((totalSec % 3600) / 60);
  const secs = totalSec % 60;
  const pad = (n) => String(n).padStart(2, '0');
  if (hrs > 0) {
    return `${hrs}h ${pad(mins)}m ${pad(secs)}s`;
  }
  return `${pad(mins)}m ${pad(secs)}s`;
}

export function formatTimestamp(epochSeconds) {
  if (!epochSeconds) return 'Unknown date';
  const date = new Date(Number(epochSeconds) * 1000);
  if (Number.isNaN(date.getTime())) return 'Unknown date';
  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date);
}

/**
 * Resolve the direct public download link in the format:
 *   `${origin}/d/${group_id}/${topic_id}/${unique_file_id}`
 */
export function resolvePublicDownloadUrl(fileItem) {
  if (!fileItem) return '';
  const path =
    fileItem.download_path ||
    (fileItem.group_id && fileItem.topic_id && fileItem.unique_file_id
      ? `/d/${fileItem.group_id}/${fileItem.topic_id}/${fileItem.unique_file_id}`
      : '');
  if (path && typeof window !== 'undefined' && window.location?.origin) {
    return `${window.location.origin}${path}`;
  }
  return fileItem.download_url || path || '';
}

export function topicColorToHex(iconColor) {
  const num = Number(iconColor);
  if (!Number.isFinite(num) || num <= 0) return '#38bdf8';
  return `#${(num & 0xffffff).toString(16).padStart(6, '0')}`;
}
