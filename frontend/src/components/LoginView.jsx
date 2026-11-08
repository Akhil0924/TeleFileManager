import React, { useState } from 'react';
import { IconFolder, IconMoon, IconSun } from './Icons.jsx';

export default function LoginView({ onLogin, darkMode, onToggleDarkMode }) {
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (!password.trim()) {
      setError('Please enter your management password.');
      return;
    }
    setSubmitting(true);
    setError('');
    try {
      await onLogin(password);
    } catch (err) {
      setError(err.message || 'Invalid password.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen glass-app-bg flex flex-col justify-between text-slate-900 dark:text-slate-100 px-4 py-8">
      <div className="flex justify-end max-w-6xl w-full mx-auto">
        <button
          type="button"
          onClick={onToggleDarkMode}
          className="glass-surface inline-flex items-center gap-2 px-3.5 py-2 rounded-xl text-sm font-medium text-slate-700 dark:text-slate-200 hover:bg-white/90 dark:hover:bg-slate-800/80 transition-all focus:outline-none focus:ring-2 focus:ring-sky-500"
          aria-label={darkMode ? 'Switch to light theme' : 'Switch to dark theme'}
        >
          {darkMode ? <IconSun className="w-4 h-4 text-amber-400" /> : <IconMoon className="w-4 h-4 text-slate-600" />}
          <span>{darkMode ? 'Light Mode' : 'Dark Mode'}</span>
        </button>
      </div>

      <main className="w-full max-w-md mx-auto my-auto">
        <div className="glass-modal rounded-3xl p-7 sm:p-9">
          <div className="flex items-center gap-3.5 mb-7">
            <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-sky-500 to-indigo-600 flex items-center justify-center text-white shadow-lg shadow-sky-500/30">
              <IconFolder className="w-6 h-6" color="currentColor" />
            </div>
            <div>
              <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
                TeleUpload
              </h1>
              <p className="text-sm text-slate-600 dark:text-slate-400">
                Telegram Forum Cloud Index &amp; Streamer
              </p>
            </div>
          </div>

          <form onSubmit={handleSubmit} className="space-y-5">
            <div>
              <label
                htmlFor="app-password-input"
                className="block text-xs font-bold uppercase tracking-wider text-slate-700 dark:text-slate-300 mb-2"
              >
                Management Password
              </label>
              <input
                id="app-password-input"
                type="password"
                autoComplete="current-password"
                autoFocus
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter APP_PASSWORD..."
                className="w-full glass-input rounded-xl px-4 py-3 text-base"
              />
            </div>

            {error && (
              <div
                role="alert"
                className="rounded-xl bg-rose-500/15 border border-rose-500/30 px-4 py-3 text-sm font-medium text-rose-700 dark:text-rose-300"
              >
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-xl bg-gradient-to-r from-sky-500 to-indigo-600 hover:from-sky-400 hover:to-indigo-500 disabled:opacity-60 text-white font-semibold py-3 px-4 text-base shadow-lg shadow-sky-500/25 transition-all focus:outline-none focus:ring-2 focus:ring-sky-500"
            >
              {submitting ? 'Signing in...' : 'Unlock Management Console'}
            </button>
          </form>

          <p className="mt-6 text-xs sm:text-sm text-slate-600 dark:text-slate-400 leading-relaxed">
            Management APIs are protected with signed <code className="font-mono">HttpOnly</code> session cookies.
            Direct download links (<code className="font-mono">/d/group/topic/fileId</code>) work without login in browsers and download managers.
          </p>
        </div>
      </main>

      <footer className="text-center text-xs text-slate-500 dark:text-slate-500">
        Powered by Hydrogram, aiohttp &amp; SQLite
      </footer>
    </div>
  );
}
