import React from 'react';
import { IconCheck, IconX } from './Icons.jsx';

export default function ToastContainer({ toasts, onDismiss }) {
  if (!toasts || toasts.length === 0) return null;

  return (
    <div
      className="fixed bottom-4 right-4 z-50 flex flex-col gap-2.5 max-w-sm w-full pointer-events-none px-4 sm:px-0"
      role="region"
      aria-label="Notifications"
      aria-live="polite"
    >
      {toasts.map((toast) => {
        const isError = toast.type === 'error';
        const isInfo = toast.type === 'info';
        return (
          <div
            key={toast.id}
            role={isError ? 'alert' : 'status'}
            className={`pointer-events-auto glass-modal flex items-start gap-3 rounded-2xl px-4 py-3.5 transition-all ${
              isError
                ? 'border-rose-400/50 dark:border-rose-500/40 text-rose-900 dark:text-rose-100'
                : isInfo
                  ? 'border-sky-400/50 dark:border-sky-500/40 text-sky-900 dark:text-sky-100'
                  : 'border-emerald-400/50 dark:border-emerald-500/40 text-emerald-900 dark:text-emerald-100'
            }`}
          >
            <span
              className={`mt-0.5 inline-flex items-center justify-center w-6 h-6 rounded-full shrink-0 ${
                isError
                  ? 'bg-rose-500/20 text-rose-600 dark:text-rose-300'
                  : isInfo
                    ? 'bg-sky-500/20 text-sky-600 dark:text-sky-300'
                    : 'bg-emerald-500/20 text-emerald-600 dark:text-emerald-300'
              }`}
            >
              {isError ? <IconX className="w-3.5 h-3.5" /> : <IconCheck className="w-3.5 h-3.5" />}
            </span>
            <div className="flex-1 text-sm font-medium leading-snug break-words">{toast.message}</div>
            <button
              type="button"
              onClick={() => onDismiss(toast.id)}
              className="text-current opacity-60 hover:opacity-100 focus:outline-none focus:ring-2 focus:ring-current rounded-lg p-1"
              aria-label="Dismiss notification"
            >
              <IconX className="w-4 h-4" />
            </button>
          </div>
        );
      })}
    </div>
  );
}
