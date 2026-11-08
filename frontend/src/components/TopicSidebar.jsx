import React, { useState } from 'react';
import { formatBytes, topicColorToHex } from '../utils/format.js';
import {
  IconBroadcast,
  IconChevronLeft,
  IconChevronRight,
  IconEdit,
  IconFolder,
  IconPlus,
  IconTrash,
  IconX,
} from './Icons.jsx';

const TOPIC_COLOR_PRESETS = [
  { label: 'Sky Blue', value: 0x6fb9f0, hex: '#6fb9f0' },
  { label: 'Amber Gold', value: 0xffd67e, hex: '#ffd67e' },
  { label: 'Violet', value: 0xcb86db, hex: '#cb86db' },
  { label: 'Emerald', value: 0x8eee98, hex: '#8eee98' },
  { label: 'Rose Pink', value: 0xff93b2, hex: '#ff93b2' },
  { label: 'Coral Red', value: 0xfb6f5f, hex: '#fb6f5f' },
];

const CHANNEL_KIND_CARDS = [
  { id: 'all', label: 'All Channel Files', badge: 'ALL' },
  { id: 'pdf', label: 'PDF Documents', badge: 'PDF' },
  { id: 'excel', label: 'Excel & CSV Sheets', badge: 'XLS' },
  { id: 'word', label: 'Word Documents', badge: 'DOC' },
  { id: 'video', label: 'Videos & Streams', badge: 'VID' },
  { id: 'audio', label: 'Audio & Podcasts', badge: 'AUD' },
  { id: 'image', label: 'Images & Graphics', badge: 'IMG' },
  { id: 'archive', label: 'Compressed Archives', badge: 'ZIP' },
];

export default function TopicSidebar({
  chats,
  selectedChatId,
  onSelectChat,
  onAddChat,
  onDeleteChat,
  isChannelMode,
  activeFileKind,
  onSelectFileKind,
  topics,
  stats,
  selectedTopicId,
  onSelectTopic,
  onCreateTopic,
  onRenameTopic,
  onDeleteTopic,
  onDropFilesIntoTopic,
  loading,
  collapsed,
  onToggleCollapsed,
  mobileOpen,
  onCloseMobile,
}) {
  const [addChatOpen, setAddChatOpen] = useState(false);
  const [newChatIdInput, setNewChatIdInput] = useState('');
  const [createOpen, setCreateOpen] = useState(false);
  const [newTitle, setNewTitle] = useState('');
  const [newColor, setNewColor] = useState(TOPIC_COLOR_PRESETS[0].value);
  const [renameTarget, setRenameTarget] = useState(null);
  const [renameTitle, setRenameTitle] = useState('');
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [busyAction, setBusyAction] = useState(false);
  const [dragOverTopicId, setDragOverTopicId] = useState(null);

  const handleAddChatSubmit = async (e) => {
    e.preventDefault();
    if (!newChatIdInput.trim()) return;
    setBusyAction(true);
    try {
      await onAddChat(newChatIdInput.trim());
      setNewChatIdInput('');
      setAddChatOpen(false);
    } finally {
      setBusyAction(false);
    }
  };

  const handleCreateSubmit = async (e) => {
    e.preventDefault();
    if (!newTitle.trim()) return;
    setBusyAction(true);
    try {
      await onCreateTopic(newTitle.trim(), newColor);
      setNewTitle('');
      setCreateOpen(false);
    } finally {
      setBusyAction(false);
    }
  };

  const handleRenameSubmit = async (e) => {
    e.preventDefault();
    if (!renameTarget || !renameTitle.trim()) return;
    setBusyAction(true);
    try {
      await onRenameTopic(renameTarget.topic_id, renameTitle.trim());
      setRenameTarget(null);
      setRenameTitle('');
    } finally {
      setBusyAction(false);
    }
  };

  const handleDeleteConfirm = async () => {
    if (!deleteTarget) return;
    setBusyAction(true);
    try {
      await onDeleteTopic(deleteTarget.topic_id);
      setDeleteTarget(null);
    } finally {
      setBusyAction(false);
    }
  };

  // Collapsed floating rounded glass island on desktop when collapsed === true
  if (collapsed && !mobileOpen) {
    return (
      <aside className="hidden lg:flex flex-col items-center py-4 px-2.5 gap-3 glass-surface rounded-3xl w-16 h-fit max-h-full overflow-hidden shrink-0 select-none">
        <button
          type="button"
          onClick={onToggleCollapsed}
          className="p-2.5 rounded-2xl glass-input hover:bg-white dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200 focus:outline-none focus:ring-2 focus:ring-sky-500"
          aria-label="Expand folders sidebar"
          title="Expand Folders & Channels Sidebar"
        >
          <IconChevronRight className="w-5 h-5" />
        </button>

        <div className="w-8 h-px bg-slate-300/60 dark:bg-white/10" />

        {/* Quick Icons for Saved Groups & Channels — scrolls only up to the last item */}
        <div className="flex flex-col items-center gap-2 overflow-y-auto w-full py-1">
          {(chats || []).map((c) => {
            const active = Number(c.chat_id) === Number(selectedChatId);
            const isChan = c.is_channel || !c.is_forum;
            return (
              <button
                key={c.chat_id}
                type="button"
                onClick={() => onSelectChat(c.chat_id)}
                className={`w-10 h-10 rounded-2xl flex items-center justify-center shrink-0 transition-all ${
                  active
                    ? isChan
                      ? 'bg-purple-600 text-white shadow-md shadow-purple-500/30'
                      : 'bg-sky-600 text-white shadow-md shadow-sky-500/30'
                    : 'glass-input text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-800'
                }`}
                title={`${c.title} (${isChan ? 'Channel' : 'Forum Group'})`}
              >
                {isChan ? <IconBroadcast className="w-5 h-5" /> : <IconFolder className="w-5 h-5" />}
              </button>
            );
          })}
          <button
            type="button"
            onClick={() => {
              onToggleCollapsed();
              setAddChatOpen(true);
            }}
            className="w-10 h-10 rounded-2xl border border-dashed border-sky-400/60 text-sky-600 dark:text-sky-400 flex items-center justify-center shrink-0 hover:bg-sky-500/10"
            title="Add Group or Channel by ID"
          >
            <IconPlus className="w-4 h-4" />
          </button>
        </div>
      </aside>
    );
  }

  const kindBreakdown = stats?.kind_breakdown || {};

  const sidebarContent = (
    <div
      className={`flex flex-col glass-surface w-80 select-none overflow-hidden ${
        mobileOpen ? 'h-full rounded-r-3xl' : 'rounded-3xl h-fit max-h-full'
      }`}
    >
      {/* Top Section: Saved Groups & Channels Switcher (Persisted in SQLite) */}
      <div className="p-4 border-b border-white/50 dark:border-white/10 space-y-3 shrink-0">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h2 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
              Groups &amp; Channels
            </h2>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              Saved in SQLite DB
            </p>
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => {
                setNewChatIdInput('');
                setAddChatOpen(true);
              }}
              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-sky-500/15 hover:bg-sky-500/25 border border-sky-500/30 text-sky-700 dark:text-sky-300 text-xs font-bold transition-all"
              title="Add another Telegram Group or Channel by ID (saved to database)"
            >
              <IconPlus className="w-3.5 h-3.5" />
              <span>Add ID</span>
            </button>
            {!mobileOpen && (
              <button
                type="button"
                onClick={onToggleCollapsed}
                className="hidden lg:inline-flex p-1.5 rounded-xl glass-input hover:bg-white dark:hover:bg-slate-800 text-slate-600 dark:text-slate-300"
                aria-label="Collapse sidebar"
                title="Collapse sidebar"
              >
                <IconChevronLeft className="w-4 h-4" />
              </button>
            )}
            {mobileOpen && (
              <button
                type="button"
                onClick={onCloseMobile}
                className="lg:hidden p-1.5 rounded-xl text-slate-600 dark:text-slate-300 hover:bg-white/60 dark:hover:bg-slate-800/60"
                aria-label="Close sidebar"
              >
                <IconX className="w-5 h-5" />
              </button>
            )}
          </div>
        </div>

        {/* List of Saved Groups & Channels */}
        <div className="space-y-1.5 max-h-36 overflow-y-auto pr-0.5">
          {(chats || []).map((c) => {
            const isSelected = Number(c.chat_id) === Number(selectedChatId);
            const isChan = c.is_channel || !c.is_forum;
            return (
              <div
                key={c.chat_id}
                className={`group flex items-center justify-between rounded-2xl px-3 py-2 text-xs transition-all ${
                  isSelected
                    ? isChan
                      ? 'bg-gradient-to-r from-purple-500/20 to-indigo-500/20 text-purple-900 dark:text-purple-100 border border-purple-400/40 font-semibold'
                      : 'bg-gradient-to-r from-sky-500/20 to-indigo-500/20 text-sky-900 dark:text-sky-100 border border-sky-400/40 font-semibold'
                    : 'text-slate-700 dark:text-slate-300 hover:bg-white/50 dark:hover:bg-white/5'
                }`}
              >
                <button
                  type="button"
                  onClick={() => onSelectChat(c.chat_id)}
                  className="flex-1 flex items-center gap-2.5 min-w-0 text-left focus:outline-none"
                >
                  <span
                    className={`w-7 h-7 rounded-xl flex items-center justify-center shrink-0 ${
                      isChan
                        ? 'bg-purple-500/20 text-purple-600 dark:text-purple-300'
                        : 'bg-sky-500/20 text-sky-600 dark:text-sky-300'
                    }`}
                  >
                    {isChan ? <IconBroadcast className="w-4 h-4" /> : <IconFolder className="w-4 h-4" />}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm">{c.title}</div>
                    <div className="flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                      <span
                        className={`uppercase font-extrabold tracking-wider ${
                          isChan ? 'text-purple-600 dark:text-purple-400' : 'text-sky-600 dark:text-sky-400'
                        }`}
                      >
                        {isChan ? 'CHANNEL' : 'FORUM'}
                      </span>
                      <span>&bull;</span>
                      <span>{c.file_count || 0} files</span>
                    </div>
                  </div>
                </button>

                {!c.is_primary && (
                  <button
                    type="button"
                    onClick={(e) => {
                      e.stopPropagation();
                      onDeleteChat(c.chat_id);
                    }}
                    className="opacity-0 group-hover:opacity-100 p-1.5 rounded-lg text-slate-400 hover:text-rose-500 hover:bg-rose-500/10"
                    title="Remove this group/channel from SQLite database"
                  >
                    <IconTrash className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            );
          })}
        </div>
      </div>

      {/* Bottom Section: Scrolls ONLY up to the end of folders / categories */}
      {isChannelMode ? (
        <div className="overflow-y-auto p-4 space-y-4">
          <div className="rounded-2xl p-4 bg-gradient-to-br from-purple-500/15 via-indigo-500/10 to-sky-500/15 border border-purple-400/30 dark:border-purple-500/30 space-y-2">
            <div className="flex items-center gap-2 text-purple-700 dark:text-purple-300">
              <IconBroadcast className="w-5 h-5" />
              <span className="text-xs font-extrabold uppercase tracking-wider">
                Broadcast Channel Mode
              </span>
            </div>
            <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
              Telegram broadcast channels store files in a flat chronological stream. Filter your channel library by media category below.
            </p>
            <div className="pt-1 flex items-center justify-between text-xs font-semibold text-slate-800 dark:text-slate-100">
              <span>{stats?.file_count || 0} Total Files</span>
              <span>{formatBytes(stats?.total_size || 0)}</span>
            </div>
          </div>

          <div className="space-y-1.5">
            <h3 className="px-1 text-xs font-bold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              Channel Media Categories
            </h3>
            {CHANNEL_KIND_CARDS.map((card) => {
              const isSelected = (activeFileKind || 'all') === card.id;
              const statObj =
                card.id === 'all'
                  ? { count: stats?.file_count || 0, size: stats?.total_size || 0 }
                  : kindBreakdown[card.id] || { count: 0, size: 0 };

              return (
                <button
                  key={card.id}
                  type="button"
                  onClick={() => {
                    onSelectFileKind(card.id);
                    if (mobileOpen) onCloseMobile();
                  }}
                  className={`w-full flex items-center justify-between px-3.5 py-2.5 rounded-2xl text-left text-sm transition-all ${
                    isSelected
                      ? 'bg-purple-500/20 text-purple-900 dark:text-purple-100 border border-purple-400/40 font-semibold shadow-xs'
                      : 'text-slate-700 dark:text-slate-200 hover:bg-white/50 dark:hover:bg-white/5'
                  }`}
                >
                  <div className="flex items-center gap-3 min-w-0">
                    <span className="px-2 py-0.5 rounded-md bg-white/70 dark:bg-slate-800 text-[10px] font-extrabold tracking-wider text-purple-600 dark:text-purple-300">
                      {card.badge}
                    </span>
                    <div className="min-w-0">
                      <div className="truncate text-sm">{card.label}</div>
                      <div className="text-xs text-slate-500 dark:text-slate-400">
                        {formatBytes(statObj.size)}
                      </div>
                    </div>
                  </div>
                  <span className="text-xs px-2.5 py-0.5 rounded-full bg-white/70 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-semibold">
                    {statObj.count}
                  </span>
                </button>
              );
            })}
          </div>
        </div>
      ) : (
        <>
          <div className="px-4 py-3 border-b border-white/50 dark:border-white/10 flex items-center justify-between gap-2 shrink-0">
            <div className="min-w-0">
              <h2 className="text-xs font-bold uppercase tracking-wider text-slate-600 dark:text-slate-300">
                Forum Topic Folders
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400 truncate">
                {stats?.topic_count || topics.length} folders &bull; {formatBytes(stats?.total_size || 0)}
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                setNewTitle('');
                setCreateOpen(true);
              }}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-gradient-to-r from-sky-500 to-indigo-600 hover:from-sky-400 hover:to-indigo-500 text-white text-xs font-semibold shadow-sm"
              title="Create new Telegram topic folder"
            >
              <IconPlus className="w-3.5 h-3.5" />
              <span>New Folder</span>
            </button>
          </div>

          {/* Folder list scrolls ONLY until the last folder */}
          <nav className="overflow-y-auto p-3 space-y-1.5" aria-label="Telegram Topics">
            <button
              type="button"
              onClick={() => {
                onSelectTopic(null);
                if (mobileOpen) onCloseMobile();
              }}
              className={`w-full flex items-center justify-between px-3.5 py-2.5 rounded-2xl text-left text-sm font-semibold transition-all ${
                selectedTopicId === null
                  ? 'bg-sky-500/15 dark:bg-sky-500/20 text-sky-700 dark:text-sky-200 border border-sky-400/40'
                  : 'text-slate-700 dark:text-slate-200 hover:bg-white/50 dark:hover:bg-white/5'
              }`}
            >
              <span className="flex items-center gap-3 min-w-0">
                <IconFolder className="w-5 h-5 shrink-0 text-sky-500" />
                <span className="truncate">All Topic Folders</span>
              </span>
              <span className="text-xs px-2.5 py-0.5 rounded-full bg-white/70 dark:bg-slate-800/90 text-slate-700 dark:text-slate-300 font-semibold">
                {stats?.file_count ?? 0}
              </span>
            </button>

            {loading && topics.length === 0 ? (
              <div className="space-y-2 pt-2 px-1" aria-hidden="true">
                {[1, 2, 3, 4].map((n) => (
                  <div
                    key={n}
                    className="h-12 rounded-2xl bg-white/50 dark:bg-slate-800/50 animate-pulse"
                  />
                ))}
              </div>
            ) : (
              topics.map((topic) => {
                const isSelected = Number(selectedTopicId) === Number(topic.topic_id);
                const isDragTarget = Number(dragOverTopicId) === Number(topic.topic_id);
                const hexColor = topicColorToHex(topic.icon_color);

                return (
                  <div
                    key={topic.topic_id}
                    onDragOver={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      setDragOverTopicId(topic.topic_id);
                    }}
                    onDragLeave={() => {
                      if (dragOverTopicId === topic.topic_id) setDragOverTopicId(null);
                    }}
                    onDrop={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      setDragOverTopicId(null);
                      const droppedFiles = Array.from(e.dataTransfer?.files || []);
                      if (droppedFiles.length > 0 && onDropFilesIntoTopic) {
                        onDropFilesIntoTopic(droppedFiles, topic.topic_id);
                      }
                    }}
                    className={`group relative flex items-center justify-between rounded-2xl px-3.5 py-2.5 text-sm transition-all ${
                      isDragTarget
                        ? 'ring-2 ring-sky-500 bg-sky-500/20'
                        : isSelected
                          ? 'bg-sky-500/15 dark:bg-sky-500/20 text-sky-800 dark:text-sky-200 border border-sky-400/40 font-semibold'
                          : 'text-slate-700 dark:text-slate-200 hover:bg-white/50 dark:hover:bg-white/5'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        onSelectTopic(topic.topic_id);
                        if (mobileOpen) onCloseMobile();
                      }}
                      className="flex-1 flex items-center gap-3 min-w-0 text-left focus:outline-none"
                    >
                      <IconFolder className="w-5 h-5 shrink-0" color={hexColor} />
                      <div className="min-w-0 flex-1">
                        <div className="text-sm font-medium truncate">{topic.title}</div>
                        <div className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                          {topic.file_count || 0} files &bull; {formatBytes(topic.total_size || 0)}
                        </div>
                      </div>
                    </button>

                    <div className="flex items-center gap-1 opacity-90 sm:opacity-75 group-hover:opacity-100 ml-2">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          setRenameTarget(topic);
                          setRenameTitle(topic.title);
                        }}
                        className="p-1.5 rounded-xl text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white hover:bg-white/60 dark:hover:bg-slate-800/70"
                        title="Rename folder on Telegram"
                      >
                        <IconEdit className="w-4 h-4" />
                      </button>
                      {!topic.is_general && Number(topic.topic_id) !== 1 && (
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setDeleteTarget(topic);
                          }}
                          className="p-1.5 rounded-xl text-slate-500 hover:text-rose-600 dark:text-slate-400 dark:hover:text-rose-400 hover:bg-rose-500/15"
                          title="Delete folder on Telegram"
                        >
                          <IconTrash className="w-4 h-4" />
                        </button>
                      )}
                    </div>
                  </div>
                );
              })
            )}
          </nav>
        </>
      )}

      {/* Add Group / Channel by ID Glass Modal */}
      {addChatOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center glass-backdrop p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="glass-modal rounded-3xl max-w-md w-full p-6 sm:p-7">
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                Add Telegram Group or Channel
              </h3>
              <button
                type="button"
                onClick={() => setAddChatOpen(false)}
                className="p-1.5 rounded-xl text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
              >
                <IconX className="w-5 h-5" />
              </button>
            </div>
            <p className="text-sm text-slate-600 dark:text-slate-300 mb-4 leading-relaxed">
              Enter the Telegram ID (just like in <code className="font-mono">.env</code>, e.g.{' '}
              <code className="font-mono">-1001234567890</code>) or <code className="font-mono">@username</code>.
              It will be saved in the SQLite database permanently so you never need to edit <code className="font-mono">.env</code>.
            </p>
            <form onSubmit={handleAddChatSubmit} className="space-y-5">
              <div>
                <label htmlFor="add-chat-id-input" className="block text-sm font-semibold text-slate-700 dark:text-slate-200 mb-2">
                  Group / Channel ID or @username
                </label>
                <input
                  id="add-chat-id-input"
                  type="text"
                  autoFocus
                  value={newChatIdInput}
                  onChange={(e) => setNewChatIdInput(e.target.value)}
                  placeholder="-1001234567890 or @my_channel"
                  className="w-full glass-input rounded-xl px-4 py-2.5 text-sm font-mono"
                />
              </div>
              <div className="flex justify-end gap-2.5">
                <button
                  type="button"
                  onClick={() => setAddChatOpen(false)}
                  className="px-4 py-2.5 rounded-xl text-sm font-semibold text-slate-700 dark:text-slate-300"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={busyAction || !newChatIdInput.trim()}
                  className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-sky-500 to-indigo-600 text-white text-sm font-semibold shadow-md"
                >
                  {busyAction ? 'Connecting & Saving...' : 'Add & Save to DB'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Create Folder Glass Modal */}
      {createOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center glass-backdrop p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="glass-modal rounded-3xl max-w-md w-full p-6 sm:p-7">
            <div className="flex items-center justify-between mb-4">
              <h3 className="text-lg font-bold text-slate-900 dark:text-white">
                Create Telegram Topic Folder
              </h3>
              <button
                type="button"
                onClick={() => setCreateOpen(false)}
                className="p-1.5 rounded-xl text-slate-500 hover:text-slate-800 dark:hover:text-slate-200"
              >
                <IconX className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleCreateSubmit} className="space-y-5">
              <div>
                <label htmlFor="new-topic-input" className="block text-sm font-semibold text-slate-700 dark:text-slate-200 mb-2">
                  Topic Folder Name
                </label>
                <input
                  id="new-topic-input"
                  type="text"
                  autoFocus
                  maxLength={128}
                  value={newTitle}
                  onChange={(e) => setNewTitle(e.target.value)}
                  placeholder="e.g., Project Backups, 4K Footage, Releases"
                  className="w-full glass-input rounded-xl px-4 py-2.5 text-sm"
                />
              </div>

              <div>
                <span className="block text-sm font-semibold text-slate-700 dark:text-slate-200 mb-2.5">
                  Topic Icon Color
                </span>
                <div className="flex items-center gap-3">
                  {TOPIC_COLOR_PRESETS.map((preset) => (
                    <button
                      key={preset.value}
                      type="button"
                      onClick={() => setNewColor(preset.value)}
                      className={`w-8 h-8 rounded-full border-2 transition-transform ${
                        newColor === preset.value
                          ? 'scale-110 border-slate-900 dark:border-white ring-2 ring-sky-500'
                          : 'border-transparent opacity-80 hover:opacity-100'
                      }`}
                      style={{ backgroundColor: preset.hex }}
                      title={preset.label}
                    />
                  ))}
                </div>
              </div>

              <div className="flex justify-end gap-2.5 pt-2">
                <button
                  type="button"
                  onClick={() => setCreateOpen(false)}
                  className="px-4 py-2.5 rounded-xl text-sm font-semibold text-slate-700 dark:text-slate-300"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={busyAction || !newTitle.trim()}
                  className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-sky-500 to-indigo-600 text-white text-sm font-semibold"
                >
                  {busyAction ? 'Creating...' : 'Create Folder'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Rename Folder Glass Modal */}
      {renameTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center glass-backdrop p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="glass-modal rounded-3xl max-w-md w-full p-6 sm:p-7">
            <h3 className="text-lg font-bold text-slate-900 dark:text-white mb-4">
              Rename Topic Folder
            </h3>
            <form onSubmit={handleRenameSubmit} className="space-y-5">
              <div>
                <label htmlFor="rename-topic-input" className="block text-sm font-semibold text-slate-700 dark:text-slate-200 mb-2">
                  New Folder Title (applied to Telegram)
                </label>
                <input
                  id="rename-topic-input"
                  type="text"
                  autoFocus
                  maxLength={128}
                  value={renameTitle}
                  onChange={(e) => setRenameTitle(e.target.value)}
                  className="w-full glass-input rounded-xl px-4 py-2.5 text-sm"
                />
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
                  disabled={busyAction || !renameTitle.trim()}
                  className="px-5 py-2.5 rounded-xl bg-gradient-to-r from-sky-500 to-indigo-600 text-white text-sm font-semibold"
                >
                  {busyAction ? 'Saving...' : 'Rename on Telegram'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Delete Folder Glass Modal */}
      {deleteTarget && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center glass-backdrop p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="glass-modal rounded-3xl max-w-md w-full p-6 sm:p-7">
            <h3 className="text-lg font-bold text-rose-600 dark:text-rose-400 mb-2.5">
              Delete Topic Folder &ldquo;{deleteTarget.title}&rdquo;?
            </h3>
            <p className="text-sm text-slate-700 dark:text-slate-300 leading-relaxed mb-6">
              This will delete the forum topic and its messages in the Telegram supergroup and remove{' '}
              <strong>{deleteTarget.file_count || 0} indexed files</strong> from TeleUpload.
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
                onClick={handleDeleteConfirm}
                className="px-5 py-2.5 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-sm font-semibold"
              >
                {busyAction ? 'Deleting...' : 'Delete Topic & Files'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );

  return (
    <>
      <aside className="hidden lg:flex flex-col shrink-0 max-h-full">{sidebarContent}</aside>

      {mobileOpen && (
        <div className="fixed inset-0 z-40 flex lg:hidden">
          <div
            className="fixed inset-0 glass-backdrop"
            onClick={onCloseMobile}
            aria-hidden="true"
          />
          <div className="relative z-10 flex h-full">{sidebarContent}</div>
        </div>
      )}
    </>
  );
}
