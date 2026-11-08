import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api } from './api.js';
import FileBrowser from './components/FileBrowser.jsx';
import FilePreviewModal from './components/FilePreviewModal.jsx';
import GlossyTooltip from './components/GlossyTooltip.jsx';
import {
  IconBroadcast,
  IconFolder,
  IconMenu,
  IconMoon,
  IconRefresh,
  IconSun,
  IconUpload,
} from './components/Icons.jsx';
import LoginView from './components/LoginView.jsx';
import ToastContainer from './components/ToastContainer.jsx';
import TopicSidebar from './components/TopicSidebar.jsx';
import UploadActivityArea from './components/UploadActivityArea.jsx';
import UploadReviewModal from './components/UploadReviewModal.jsx';

const PAGE_LIMIT = 40;

export default function App() {
  // Persistent Dark/Light Theme
  const [darkMode, setDarkMode] = useState(() => {
    try {
      const saved = localStorage.getItem('teleupload_theme');
      if (saved === 'dark') return true;
      if (saved === 'light') return false;
      return window.matchMedia?.('(prefers-color-scheme: dark)').matches ?? true;
    } catch {
      return true;
    }
  });

  useEffect(() => {
    const root = document.documentElement;
    if (darkMode) {
      root.classList.add('dark');
      localStorage.setItem('teleupload_theme', 'dark');
    } else {
      root.classList.remove('dark');
      localStorage.setItem('teleupload_theme', 'light');
    }
  }, [darkMode]);

  // Persistent Collapse/Expand States for Both Sidebars (Folders & Upload Tasks)
  const [foldersCollapsed, setFoldersCollapsed] = useState(() => {
    try {
      return localStorage.getItem('teleupload_folders_collapsed') === 'true';
    } catch {
      return false;
    }
  });

  const [tasksCollapsed, setTasksCollapsed] = useState(() => {
    try {
      return localStorage.getItem('teleupload_tasks_collapsed') === 'true';
    } catch {
      return false;
    }
  });

  const toggleFoldersCollapsed = () => {
    setFoldersCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('teleupload_folders_collapsed', String(next));
      } catch {
        // ignore
      }
      return next;
    });
  };

  const toggleTasksCollapsed = () => {
    setTasksCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('teleupload_tasks_collapsed', String(next));
      } catch {
        // ignore
      }
      return next;
    });
  };

  // Auth & Multi-Chat (Groups & Channels) State
  const [authChecking, setAuthChecking] = useState(true);
  const [authenticated, setAuthenticated] = useState(false);
  const [chats, setChats] = useState([]);
  const [selectedChatId, setSelectedChatId] = useState(null);
  const [chatTitle, setChatTitle] = useState('Telegram Forum Supergroup');
  const [isSyncing, setIsSyncing] = useState(false);

  // Topics & Files State
  const [topics, setTopics] = useState([]);
  const [globalStats, setGlobalStats] = useState({
    topic_count: 0,
    file_count: 0,
    total_size: 0,
    kind_breakdown: {},
  });
  const [selectedTopicId, setSelectedTopicId] = useState(null);
  const [files, setFiles] = useState([]);
  const [totalFiles, setTotalFiles] = useState(0);
  const [totalBytes, setTotalBytes] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [loadingTopics, setLoadingTopics] = useState(false);
  const [loadingFiles, setLoadingFiles] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);

  // Query / Filter / Sort / Preview State
  const [search, setSearch] = useState('');
  const [debouncedSearch, setDebouncedSearch] = useState('');
  const [fileKind, setFileKind] = useState('all');
  const [sortBy, setSortBy] = useState('date');
  const [sortDir, setSortDir] = useState('desc');
  const [previewFile, setPreviewFile] = useState(null);

  // Upload Review & Live Progress State
  const [reviewFiles, setReviewFiles] = useState(null);
  const [reviewDefaultTopicId, setReviewDefaultTopicId] = useState(1);
  const [stageProgress, setStageProgress] = useState(null);
  const [uploadTasks, setUploadTasks] = useState([]);
  const [shouldPollUploads, setShouldPollUploads] = useState(true);
  const xhrAbortRef = useRef(null);
  const completedSetRef = useRef(new Set());
  const failedSetRef = useRef(new Set());

  // Mobile Drawers (Mutually Exclusive so they never overlap) & Toasts
  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [mobileUploadsOpen, setMobileUploadsOpen] = useState(false);
  const [toasts, setToasts] = useState([]);

  const openMobileFoldersDrawer = () => {
    setMobileUploadsOpen(false);
    setMobileSidebarOpen(true);
  };

  const openMobileUploadsDrawer = () => {
    setMobileSidebarOpen(false);
    setMobileUploadsOpen(true);
  };

  const addToast = useCallback((message, type = 'success') => {
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`;
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  const dismissToast = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search);
    }, 250);
    return () => clearTimeout(timer);
  }, [search]);

  const fetchChats = useCallback(async () => {
    try {
      const data = await api.listChats();
      const chatList = data.chats || [];
      setChats(chatList);
      setSelectedChatId((prev) => {
        if (prev && chatList.some((c) => Number(c.chat_id) === Number(prev))) {
          return prev;
        }
        return data.primary_chat_id || chatList[0]?.chat_id || null;
      });
    } catch {
      // ignore
    }
  }, []);

  const fetchTopics = useCallback(async () => {
    setLoadingTopics(true);
    try {
      const data = await api.listTopics(selectedChatId);
      setTopics(data.topics || []);
      if (data.stats) setGlobalStats(data.stats);
      if (data.chat_title) setChatTitle(data.chat_title);
      setIsSyncing(Boolean(data.is_syncing));
    } catch (err) {
      if (err.status === 401) {
        setAuthenticated(false);
      } else {
        addToast(err.message || 'Failed to load topics.', 'error');
      }
    } finally {
      setLoadingTopics(false);
    }
  }, [selectedChatId, addToast]);

  const activeChatObj = chats.find((c) => Number(c.chat_id) === Number(selectedChatId));
  const isChannelMode = Boolean(
    activeChatObj && (activeChatObj.is_channel || !activeChatObj.is_forum)
  );

  const fetchFiles = useCallback(
    async ({ reset = true, customOffset = 0 } = {}) => {
      if (reset) {
        setLoadingFiles(true);
      } else {
        setLoadingMore(true);
      }
      try {
        const res = await api.listFiles({
          chatId: selectedChatId,
          topicId: isChannelMode ? null : selectedTopicId,
          search: debouncedSearch,
          fileKind,
          sortBy,
          sortDir,
          limit: PAGE_LIMIT,
          offset: reset ? 0 : customOffset,
        });
        setFiles((prev) => (reset ? res.items || [] : [...prev, ...(res.items || [])]));
        setTotalFiles(res.total || 0);
        setTotalBytes(res.total_bytes || 0);
        setHasMore(Boolean(res.has_more));
      } catch (err) {
        if (err.status === 401) {
          setAuthenticated(false);
        } else {
          addToast(err.message || 'Failed to load files.', 'error');
        }
      } finally {
        setLoadingFiles(false);
        setLoadingMore(false);
      }
    },
    [selectedChatId, isChannelMode, selectedTopicId, debouncedSearch, fileKind, sortBy, sortDir, addToast]
  );

  useEffect(() => {
    let mounted = true;
    (async () => {
      try {
        const session = await api.getSession();
        if (!mounted) return;
        setAuthenticated(Boolean(session.authenticated));
        if (session.chat_title) setChatTitle(session.chat_title);
        if (session.primary_chat_id) setSelectedChatId(session.primary_chat_id);
        setIsSyncing(Boolean(session.is_syncing));
      } catch {
        if (mounted) setAuthenticated(false);
      } finally {
        if (mounted) setAuthChecking(false);
      }
    })();
    return () => {
      mounted = false;
    };
  }, []);

  useEffect(() => {
    if (!authenticated) return;
    fetchChats();
  }, [authenticated, fetchChats]);

  useEffect(() => {
    if (!authenticated) return;
    fetchTopics();
  }, [authenticated, fetchTopics]);

  useEffect(() => {
    if (!authenticated) return;
    fetchFiles({ reset: true });
  }, [authenticated, fetchFiles]);

  // Smart Adaptive Polling for Upload Tasks
  useEffect(() => {
    if (!authenticated || !shouldPollUploads) return;

    let cancelled = false;
    const poll = async () => {
      if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
        return;
      }
      try {
        const res = await api.listUploads();
        if (cancelled) return;
        const tasks = res.tasks || [];
        setUploadTasks(tasks);

        let newlyCompleted = 0;
        let anyActive = false;
        for (const t of tasks) {
          if (t.status === 'queued' || t.status === 'uploading' || t.status === 'receiving') {
            anyActive = true;
          }
          if (t.status === 'completed' && !completedSetRef.current.has(t.item_id)) {
            completedSetRef.current.add(t.item_id);
            newlyCompleted += 1;
            addToast(`Uploaded "${t.display_title}" to Telegram.`, 'success');
          } else if (t.status === 'failed' && !failedSetRef.current.has(t.item_id)) {
            failedSetRef.current.add(t.item_id);
            addToast(`Upload failed for "${t.display_title}": ${t.error || 'Unknown error'}`, 'error');
          }
        }
        if (newlyCompleted > 0) {
          fetchChats();
          fetchTopics();
          fetchFiles({ reset: true });
        }
        if (!anyActive && !stageProgress?.active) {
          setShouldPollUploads(false);
        }
      } catch {
        // ignore transient polling errors
      }
    };

    poll();
    const interval = setInterval(poll, 1500);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, [authenticated, shouldPollUploads, stageProgress, addToast, fetchChats, fetchTopics, fetchFiles]);

  const handleLogin = async (password) => {
    await api.login(password);
    setAuthenticated(true);
    setShouldPollUploads(true);
    addToast('Signed in to TeleUpload management console.', 'info');
  };

  const handleLogout = async () => {
    await api.logout();
    setAuthenticated(false);
    addToast('Signed out.', 'info');
  };

  const handleSelectChat = (chatId) => {
    setSelectedChatId(Number(chatId));
    setSelectedTopicId(null);
    setFileKind('all');
  };

  const handleAddChat = async (chatIdentifier) => {
    try {
      const res = await api.addChat(chatIdentifier);
      if (res.chats) setChats(res.chats);
      if (res.chat?.chat_id) {
        setSelectedChatId(res.chat.chat_id);
        setSelectedTopicId(null);
      }
      addToast(
        `Added & saved "${res.chat?.title || chatIdentifier}" (${res.chat?.is_channel ? 'Channel' : 'Group'}) to database.`,
        'success'
      );
      setTimeout(() => {
        fetchChats();
        fetchTopics();
        fetchFiles({ reset: true });
      }, 2000);
    } catch (err) {
      addToast(err.message || 'Could not add Telegram group/channel.', 'error');
      throw err;
    }
  };

  const handleDeleteChat = async (chatId) => {
    try {
      const res = await api.deleteChat(chatId);
      const nextChats = res.chats || [];
      setChats(nextChats);
      if (Number(selectedChatId) === Number(chatId)) {
        setSelectedChatId(nextChats[0]?.chat_id || null);
        setSelectedTopicId(null);
      }
      addToast('Removed group/channel from database.', 'info');
    } catch (err) {
      addToast(err.message || 'Failed to remove group/channel.', 'error');
    }
  };

  const handleTriggerSync = async () => {
    try {
      setIsSyncing(true);
      await api.triggerSync(selectedChatId);
      addToast('Telegram history sync started.', 'info');
      setTimeout(() => {
        fetchChats();
        fetchTopics();
        fetchFiles({ reset: true });
      }, 2000);
    } catch (err) {
      setIsSyncing(false);
      addToast(err.message || 'Failed to start sync.', 'error');
    }
  };

  const handleCreateTopic = async (title, iconColor) => {
    try {
      const res = await api.createTopic(title, iconColor, selectedChatId);
      await fetchTopics();
      if (res.topic?.topic_id) {
        setSelectedTopicId(res.topic.topic_id);
      }
      addToast(`Created folder "${title}" in Telegram.`, 'success');
    } catch (err) {
      addToast(err.message || 'Failed to create folder.', 'error');
      throw err;
    }
  };

  const handleRenameTopic = async (topicId, title) => {
    try {
      await api.renameTopic(topicId, title, selectedChatId);
      await fetchTopics();
      await fetchFiles({ reset: true });
      addToast(`Renamed folder to "${title}".`, 'success');
    } catch (err) {
      addToast(err.message || 'Failed to rename folder.', 'error');
      throw err;
    }
  };

  const handleDeleteTopic = async (topicId) => {
    try {
      await api.deleteTopic(topicId, selectedChatId);
      if (Number(selectedTopicId) === Number(topicId)) {
        setSelectedTopicId(null);
      }
      await fetchTopics();
      await fetchFiles({ reset: true });
      addToast('Deleted folder from Telegram and SQLite index.', 'info');
    } catch (err) {
      addToast(err.message || 'Failed to delete folder.', 'error');
      throw err;
    }
  };

  const handleRenameFile = async (messageId, customFilename) => {
    try {
      const res = await api.renameFile(messageId, customFilename, selectedChatId);
      setFiles((prev) =>
        prev.map((f) => (f.message_id === messageId ? res.file : f))
      );
      addToast(`Updated download filename to "${res.file.display_filename}".`, 'success');
    } catch (err) {
      addToast(err.message || 'Failed to rename file.', 'error');
      throw err;
    }
  };

  const handleDeleteFile = async (messageId) => {
    try {
      await api.deleteFile(messageId, selectedChatId);
      setFiles((prev) => prev.filter((f) => f.message_id !== messageId));
      setTotalFiles((prev) => Math.max(0, prev - 1));
      fetchChats();
      fetchTopics();
      addToast('Deleted file from Telegram and index.', 'info');
    } catch (err) {
      addToast(err.message || 'Failed to delete file.', 'error');
      throw err;
    }
  };

  const handleDownloadAndCopyLink = async (_file, url) => {
    try {
      await navigator.clipboard.writeText(url);
      addToast(`Downloading & copied direct link: ${url}`, 'info');
    } catch {
      // Download proceeds via anchor href even if clipboard permission is denied
    }
  };

  const handleOpenUploadReview = (selectedFiles, targetTopic = null) => {
    const chosenTopic = isChannelMode
      ? 1
      : targetTopic !== null && targetTopic !== undefined
        ? Number(targetTopic)
        : selectedTopicId !== null
          ? Number(selectedTopicId)
          : topics[0]?.topic_id || 1;
    setReviewDefaultTopicId(chosenTopic);
    setReviewFiles(selectedFiles);
  };

  const handleConfirmUploadBatch = async ({ topicId, reviewedItems }) => {
    setReviewFiles(null);
    setTasksCollapsed(false);
    setMobileSidebarOpen(false);
    setMobileUploadsOpen(true);
    setShouldPollUploads(true);
    setStageProgress({
      active: true,
      loaded: 0,
      total: reviewedItems.reduce((acc, item) => acc + (item.file?.size || 0), 0),
      percent: 0,
      speedBps: 0,
      etaSeconds: null,
      elapsedSec: 0,
      label: `Staging ${reviewedItems.length} ${reviewedItems.length === 1 ? 'file' : 'files'}...`,
    });

    try {
      const res = await api.uploadReviewedBatch({
        chatId: selectedChatId,
        topicId,
        reviewedItems,
        onRegisterAbort: (abortFn) => {
          xhrAbortRef.current = abortFn;
        },
        onStageProgress: (prog) => {
          setStageProgress((prev) => (prev ? { ...prev, ...prog, active: true } : null));
        },
      });
      xhrAbortRef.current = null;
      setStageProgress(null);
      if (res.tasks) {
        setUploadTasks(res.tasks);
      }
      setShouldPollUploads(true);
      addToast(
        `Queued ${reviewedItems.length} ${reviewedItems.length === 1 ? 'file' : 'files'} for Telegram upload.`,
        'info'
      );
    } catch (err) {
      xhrAbortRef.current = null;
      setStageProgress(null);
      if (err.aborted) {
        addToast('Upload staging cancelled.', 'info');
      } else {
        addToast(err.message || 'Upload staging failed.', 'error');
      }
    }
  };

  const handleCancelSingleTask = async (itemId) => {
    try {
      const res = await api.cancelUploadTask(itemId);
      if (res.tasks) setUploadTasks(res.tasks);
      addToast('Cancelled upload task.', 'info');
    } catch (err) {
      addToast(err.message || 'Could not cancel upload task.', 'error');
    }
  };

  const handleCancelAllTasks = async () => {
    if (xhrAbortRef.current) {
      try {
        xhrAbortRef.current();
      } catch {
        // ignore
      }
      xhrAbortRef.current = null;
      setStageProgress(null);
    }
    try {
      const res = await api.cancelAllUploads();
      if (res.tasks) setUploadTasks(res.tasks);
      addToast('Cancelled all active and queued upload tasks.', 'info');
    } catch (err) {
      addToast(err.message || 'Could not cancel uploads.', 'error');
    }
  };

  const handleClearCompletedUploads = async () => {
    try {
      const res = await api.clearCompletedUploads();
      setUploadTasks(res.tasks || []);
    } catch (err) {
      addToast(err.message || 'Could not clear upload history.', 'error');
    }
  };

  if (authChecking) {
    return (
      <div className="min-h-screen glass-app-bg flex items-center justify-center text-slate-700 dark:text-slate-300">
        <div className="glass-surface px-6 py-4 rounded-3xl flex items-center gap-3 text-base font-semibold">
          <span className="w-5 h-5 rounded-full border-2 border-sky-500 border-t-transparent animate-spin" />
          <span>Loading TeleUpload...</span>
        </div>
      </div>
    );
  }

  if (!authenticated) {
    return (
      <>
        <LoginView
          onLogin={handleLogin}
          darkMode={darkMode}
          onToggleDarkMode={() => setDarkMode((d) => !d)}
        />
        <ToastContainer toasts={toasts} onDismiss={dismissToast} />
        <GlossyTooltip />
      </>
    );
  }

  const currentTopicObj = topics.find((t) => Number(t.topic_id) === Number(selectedTopicId));
  const activeWorkspaceTitle = activeChatObj ? activeChatObj.title : chatTitle;
  const currentTopicTitle = isChannelMode
    ? activeWorkspaceTitle
    : currentTopicObj
      ? currentTopicObj.title
      : 'All Topic Folders';

  const activeUploadCount =
    (stageProgress?.active ? 1 : 0) +
    uploadTasks.filter((t) => t.status === 'queued' || t.status === 'uploading' || t.status === 'receiving').length;

  return (
    <div className="min-h-screen lg:h-dvh lg:overflow-hidden glass-app-bg flex flex-col p-2.5 sm:p-4 gap-3 sm:gap-4 text-slate-900 dark:text-slate-100">
      {/* Top Floating Rounded Glass Header Island — Responsive on Mobile with Zero Overlap */}
      <header className="z-20 min-h-16 py-2 sm:py-2.5 glass-surface rounded-3xl px-3 sm:px-6 flex items-center justify-between gap-2 sm:gap-4 shrink-0">
        {/* Left: Folders Drawer Button + Brand Badge + Active Folder/Channel Title */}
        <div className="flex items-center gap-2 sm:gap-3 min-w-0 flex-1">
          <button
            type="button"
            onClick={openMobileFoldersDrawer}
            className="lg:hidden p-2 rounded-2xl glass-input text-slate-700 dark:text-slate-200 shrink-0"
            aria-label="Open topic folders sidebar"
            title="Open Folders & Channels"
          >
            <IconMenu className="w-5 h-5" />
          </button>

          <div
            className={`hidden xs:flex sm:flex w-9 h-9 sm:w-10 sm:h-10 rounded-2xl items-center justify-center text-white shadow-md shrink-0 ${
              isChannelMode
                ? 'bg-gradient-to-br from-purple-600 to-indigo-600 shadow-purple-500/20'
                : 'bg-gradient-to-br from-sky-500 to-indigo-600 shadow-sky-500/20'
            }`}
          >
            {isChannelMode ? (
              <IconBroadcast className="w-4 h-4 sm:w-5 sm:h-5" />
            ) : (
              <IconFolder className="w-4 h-4 sm:w-5 sm:h-5" color="currentColor" />
            )}
          </div>

          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2">
              <h1 className="text-sm sm:text-lg font-bold tracking-tight text-slate-900 dark:text-white truncate">
                TeleUpload
              </h1>
              <span
                className={`hidden md:inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-bold border truncate max-w-xs ${
                  isChannelMode
                    ? 'bg-purple-500/15 text-purple-700 dark:text-purple-300 border-purple-400/30'
                    : 'bg-sky-500/15 text-sky-700 dark:text-sky-300 border-sky-400/30'
                }`}
              >
                <span>{isChannelMode ? 'CHANNEL:' : 'GROUP:'}</span>
                <span className="truncate">{activeWorkspaceTitle}</span>
              </span>
            </div>
            <p className="text-[11px] sm:text-sm text-slate-600 dark:text-slate-300 truncate">
              {isChannelMode ? (
                <>
                  Channel: <strong className="text-purple-700 dark:text-purple-300">{activeWorkspaceTitle}</strong>
                </>
              ) : (
                <>
                  Folder: <strong className="text-slate-900 dark:text-white">{currentTopicTitle}</strong>
                </>
              )}
            </p>
          </div>
        </div>

        {/* Right: Well-spaced Action Controls (Never overlaps left brand icon on mobile) */}
        <div className="flex items-center gap-1.5 sm:gap-2 shrink-0">
          <button
            type="button"
            onClick={toggleFoldersCollapsed}
            className="hidden lg:inline-flex items-center gap-1.5 px-3 py-2 rounded-2xl glass-input hover:bg-white dark:hover:bg-slate-800 text-xs font-semibold"
            title={foldersCollapsed ? 'Expand Left Sidebar (Folders & Channels)' : 'Collapse Left Sidebar'}
          >
            <IconFolder className="w-3.5 h-3.5 text-sky-500" />
            <span>{foldersCollapsed ? 'Show Folders' : 'Hide Folders'}</span>
          </button>

          <button
            type="button"
            onClick={() => {
              if (window.innerWidth >= 1280) {
                toggleTasksCollapsed();
              } else {
                openMobileUploadsDrawer();
              }
            }}
            className="inline-flex items-center gap-1.5 px-2.5 sm:px-3 py-2 rounded-2xl glass-input hover:bg-white dark:hover:bg-slate-800 text-xs sm:text-sm font-semibold"
            title="Toggle Upload Tasks Sidebar"
          >
            <IconUpload className="w-4 h-4 text-sky-500 shrink-0" />
            <span className="hidden md:inline">
              {tasksCollapsed ? 'Show Tasks' : 'Tasks'}
            </span>
            <span
              className={`px-1.5 py-0.2 rounded-full text-[11px] font-bold ${
                activeUploadCount > 0
                  ? 'bg-sky-500 text-white'
                  : 'bg-slate-200/80 dark:bg-slate-800 text-slate-700 dark:text-slate-300'
              }`}
            >
              {activeUploadCount || uploadTasks.length}
            </span>
          </button>

          <button
            type="button"
            onClick={handleTriggerSync}
            disabled={isSyncing}
            className="inline-flex items-center gap-1.5 p-2 sm:px-3 sm:py-2 rounded-2xl glass-input hover:bg-white dark:hover:bg-slate-800 text-xs sm:text-sm font-semibold transition-all disabled:opacity-60"
            title="Sync messages from Telegram"
            aria-label="Sync messages from Telegram"
          >
            <IconRefresh className={`w-4 h-4 ${isSyncing ? 'animate-spin text-sky-500' : ''}`} />
            <span className="hidden md:inline">{isSyncing ? 'Syncing...' : 'Sync'}</span>
          </button>

          <button
            type="button"
            onClick={() => setDarkMode((d) => !d)}
            className="p-2 rounded-2xl glass-input hover:bg-white dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200"
            aria-label={darkMode ? 'Switch to light theme' : 'Switch to dark theme'}
            title={darkMode ? 'Switch to light theme' : 'Switch to dark theme'}
          >
            {darkMode ? <IconSun className="w-4 h-4 text-amber-400" /> : <IconMoon className="w-4 h-4" />}
          </button>

          <button
            type="button"
            onClick={handleLogout}
            className="px-2.5 sm:px-3 py-2 rounded-2xl glass-input hover:bg-rose-500/15 hover:text-rose-600 dark:hover:text-rose-400 text-xs sm:text-sm font-semibold text-slate-700 dark:text-slate-200 transition-colors whitespace-nowrap"
            title="Sign out of management console"
          >
            Sign Out
          </button>
        </div>
      </header>

      {/* Main 3-Island Bento Layout: Spaced from Screen Edges, Independent Scroll */}
      <div className="flex-1 flex min-h-0 gap-3.5 sm:gap-4 items-start">
        <TopicSidebar
          chats={chats}
          selectedChatId={selectedChatId}
          onSelectChat={handleSelectChat}
          onAddChat={handleAddChat}
          onDeleteChat={handleDeleteChat}
          isChannelMode={isChannelMode}
          activeFileKind={fileKind}
          onSelectFileKind={setFileKind}
          topics={topics}
          stats={globalStats}
          selectedTopicId={selectedTopicId}
          onSelectTopic={(id) => setSelectedTopicId(id)}
          onCreateTopic={handleCreateTopic}
          onRenameTopic={handleRenameTopic}
          onDeleteTopic={handleDeleteTopic}
          onDropFilesIntoTopic={(droppedFiles, topicId) => handleOpenUploadReview(droppedFiles, topicId)}
          loading={loadingTopics}
          collapsed={foldersCollapsed}
          onToggleCollapsed={toggleFoldersCollapsed}
          mobileOpen={mobileSidebarOpen}
          onCloseMobile={() => setMobileSidebarOpen(false)}
        />

        <main className="flex-1 flex flex-col min-w-0 h-full min-h-0">
          <FileBrowser
            files={files}
            totalFiles={totalFiles}
            totalBytes={totalBytes}
            hasMore={hasMore}
            loading={loadingFiles}
            loadingMore={loadingMore}
            search={search}
            onSearchChange={setSearch}
            fileKind={fileKind}
            onFileKindChange={setFileKind}
            sortBy={sortBy}
            sortDir={sortDir}
            onSortChange={(by, dir) => {
              setSortBy(by);
              setSortDir(dir);
            }}
            onLoadMore={() => fetchFiles({ reset: false, customOffset: files.length })}
            onRenameFile={handleRenameFile}
            onDeleteFile={handleDeleteFile}
            onStageFilesForUpload={(selected) => handleOpenUploadReview(selected, selectedTopicId)}
            onDownloadAndCopyLink={handleDownloadAndCopyLink}
            onPreviewFile={(fileItem) => setPreviewFile(fileItem)}
            currentTopicTitle={currentTopicTitle}
            isChannelMode={isChannelMode}
          />
        </main>

        <UploadActivityArea
          stageProgress={stageProgress}
          uploadTasks={uploadTasks}
          onCancelSingleTask={handleCancelSingleTask}
          onCancelAllTasks={handleCancelAllTasks}
          onClearCompleted={handleClearCompletedUploads}
          collapsed={tasksCollapsed}
          onToggleCollapsed={toggleTasksCollapsed}
          mobileOpen={mobileUploadsOpen}
          onCloseMobile={() => setMobileUploadsOpen(false)}
        />
      </div>

      {/* Universal File Preview Glass Popup */}
      {previewFile && (
        <FilePreviewModal
          file={previewFile}
          onClose={() => setPreviewFile(null)}
          onDownloadAndCopyLink={handleDownloadAndCopyLink}
        />
      )}

      {/* Upload Review & Reorder Glass Dialog */}
      {reviewFiles && (
        <UploadReviewModal
          isOpen={Boolean(reviewFiles)}
          initialFiles={reviewFiles}
          topics={topics.length > 0 ? topics : [{ topic_id: 1, title: 'General' }]}
          defaultTopicId={reviewDefaultTopicId}
          isChannelMode={isChannelMode}
          chatTitle={activeWorkspaceTitle}
          onCancel={() => setReviewFiles(null)}
          onConfirmUpload={handleConfirmUploadBatch}
        />
      )}

      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
      <GlossyTooltip />
    </div>
  );
}
