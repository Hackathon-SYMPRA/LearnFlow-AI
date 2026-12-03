import React, { useState, useEffect, useCallback, useMemo } from "react";
import { motion } from "framer-motion";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
} from "@/components/ui/Card";
import { NoChatHistory } from "@/components/ui/EmptyState";
import { PageLoader } from "@/components/ui/Spinner";
import {
  Search,
  Trash2,
  ChevronRight,
  MessageSquare,
  GraduationCap,
  Calendar,
  Edit2,
  X,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { ROUTES } from "@/constants";
import { Button } from "@/components/ui/Button";
import { cn, formatRelativeTime, truncateText } from "@/utils/format";
import { chatService, mockTestService } from "@/services";
import { toast } from "sonner";

const unwrap = (res) => res?.data?.data ?? res?.data ?? res;

export const HistoryPage = () => {
  const navigate = useNavigate();
  const [sessions, setSessions] = useState([]);
  const [mockTests, setMockTests] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [debouncedSearch, setDebouncedSearch] = useState("");
  const [filter, setFilter] = useState("all"); // "all" | "general" | "teacher"
  const [visibleCount, setVisibleCount] = useState(20);
  const [hasMoreServer, setHasMoreServer] = useState(false);

  const [deletingItem, setDeletingItem] = useState(null);
  const [renamingItem, setRenamingItem] = useState(null);
  const [renameValue, setRenameValue] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(search.trim());
    }, 250);
    return () => clearTimeout(timer);
  }, [search]);

  const fetchHistory = useCallback(async (q = "") => {
    setLoading(true);
    try {
      const [chatRes, mtRes] = await Promise.allSettled([
        chatService.listSessions({ skip: 0, limit: 100, ...(q ? { q } : {}) }),
        mockTestService.list({ limit: 100 }),
      ]);

      if (chatRes.status === "fulfilled") {
        const list = unwrap(chatRes.value) || [];
        setSessions(Array.isArray(list) ? list : []);
        setHasMoreServer(Array.isArray(list) && list.length >= 100);
      } else {
        toast.error("Failed to load chat history");
      }

      if (mtRes.status === "fulfilled") {
        const mtList = unwrap(mtRes.value) || [];
        setMockTests(Array.isArray(mtList) ? mtList : []);
      }
    } catch {
      toast.error("Failed to load history");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchHistory(debouncedSearch);
  }, [debouncedSearch, fetchHistory]);

  const handleLoadMoreServer = async () => {
    try {
      const res = await chatService.listSessions({
        skip: sessions.length,
        limit: 100,
        ...(debouncedSearch ? { q: debouncedSearch } : {}),
      });
      const more = unwrap(res) || [];
      if (Array.isArray(more) && more.length > 0) {
        setSessions((prev) => [...prev, ...more]);
        setHasMoreServer(more.length >= 100);
      } else {
        setHasMoreServer(false);
      }
      setVisibleCount((c) => c + 20);
    } catch {
      toast.error("Failed to load older conversations");
    }
  };

  const handleConfirmDelete = async () => {
    if (!deletingItem) return;
    const id = deletingItem.id || deletingItem._id;
    try {
      if (deletingItem._kind === "mock_test") {
        await mockTestService.remove(id);
        setMockTests((prev) => prev.filter((m) => (m.id || m._id) !== id));
      } else {
        await chatService.deleteSession(id);
        setSessions((prev) => prev.filter((s) => (s.id || s._id) !== id));
      }
      setDeletingItem(null);
      toast.success("Conversation deleted");
    } catch {
      toast.error("Failed to delete conversation");
    }
  };

  const handleRenameSubmit = async (e) => {
    e.preventDefault();
    if (!renamingItem || !renameValue.trim()) return;
    const id = renamingItem.id || renamingItem._id;
    try {
      await chatService.updateSession(id, { title: renameValue.trim() });
      setSessions((prev) =>
        prev.map((s) => ((s.id || s._id) === id ? { ...s, title: renameValue.trim() } : s)),
      );
      setRenamingItem(null);
      toast.success("Conversation renamed");
    } catch {
      toast.error("Failed to rename conversation");
    }
  };

  const combinedItems = useMemo(() => {
    const normalizedChats = sessions.map((s) => ({
      ...s,
      id: s.id || s._id,
      _kind: "chat",
      isTeacher: s.chat_type === "Teacher" || s.chat_type === "ai_teacher",
      preview:
        s.messages && s.messages.length > 0
          ? String(s.messages[s.messages.length - 1]?.content || "")
          : "No messages yet",
      allMessageText: (s.messages || [])
        .map((m) => String(m?.content || ""))
        .join(" "),
      messageCount: (s.messages || []).length,
      sortTime: s.updated_at || s.created_at || "",
    }));

    const normalizedMocks = mockTests.map((mt) => {
      const items = mt.items || [];
      const lastItem = items[items.length - 1];
      const allText = [
        mt.current_question || "",
        mt.topic || "",
        mt.document_name || "",
        ...items.flatMap((it) => [it.question || "", it.user_answer || "", it.feedback || ""]),
      ].join(" ");
      return {
        ...mt,
        id: mt.id || mt._id,
        _kind: "mock_test",
        isTeacher: true,
        title: `Oral Exam: ${mt.topic || mt.document_name || "AI Teacher"}`,
        preview: lastItem?.question || mt.current_question || `Status: ${mt.status || "Active"}`,
        allMessageText: allText,
        messageCount: items.length * 2 + (mt.current_question ? 1 : 0),
        sortTime: mt.updated_at || mt.created_at || "",
      };
    });

    return [...normalizedChats, ...normalizedMocks].sort((a, b) =>
      String(b.sortTime).localeCompare(String(a.sortTime)),
    );
  }, [sessions, mockTests]);

  const filtered = useMemo(() => {
    const query = search.trim().toLowerCase();
    return combinedItems.filter((item) => {
      if (filter === "general" && item.isTeacher) return false;
      if (filter === "teacher" && !item.isTeacher) return false;
      if (query) {
        const hay = `${item.title || ""} ${item.preview || ""} ${item.allMessageText || ""}`.toLowerCase();
        if (!hay.includes(query)) return false;
      }
      return true;
    });
  }, [combinedItems, filter, search]);

  const visibleItems = filtered.slice(0, visibleCount);

  if (loading && sessions.length === 0 && mockTests.length === 0) {
    return <PageLoader />;
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-6 pb-12"
    >
      <div>
        <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100">
          Chat History
        </h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Search across full conversation transcripts and AI Teacher oral exams
        </p>
      </div>

      <Card>
        <CardHeader>
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <CardTitle>Past Conversations</CardTitle>
              <CardDescription>
                {filtered.length} conversation{filtered.length !== 1 ? "s" : ""} found
              </CardDescription>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative w-full sm:w-72">
                <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  type="search"
                  placeholder="Search titles or any message..."
                  value={search}
                  onChange={(e) => {
                    setSearch(e.target.value);
                    setVisibleCount(20);
                  }}
                  className="input-base pl-9"
                  aria-label="Search chat history"
                />
              </div>
              <div className="flex rounded-lg border border-slate-200 dark:border-slate-700 p-0.5 bg-slate-100 dark:bg-slate-800">
                {[
                  { id: "all", label: "All" },
                  { id: "general", label: "AI Chat" },
                  { id: "teacher", label: "AI Teacher" },
                ].map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => {
                      setFilter(f.id);
                      setVisibleCount(20);
                    }}
                    className={cn(
                      "px-3 py-1.5 text-xs font-medium rounded-md transition-all",
                      filter === f.id
                        ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100 shadow-sm"
                        : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100",
                    )}
                  >
                    {f.label}
                  </button>
                ))}
              </div>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          {filtered.length === 0 ? (
            <NoChatHistory onStartChat={() => navigate(ROUTES.chat)} />
          ) : (
            <div className="space-y-4">
              <ul className="divide-y divide-slate-200 dark:divide-slate-800">
                {visibleItems.map((item) => (
                  <li key={`${item._kind}-${item.id}`}>
                    <div
                      role="button"
                      tabIndex={0}
                      onClick={() =>
                        navigate(item.isTeacher ? `/ai-teacher/${item.id}` : `/chat/${item.id}`)
                      }
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          navigate(item.isTeacher ? `/ai-teacher/${item.id}` : `/chat/${item.id}`);
                        }
                      }}
                      className="w-full flex items-center gap-4 py-4 text-left first:pt-0 last:pb-0 hover:bg-slate-50 dark:hover:bg-slate-800/50 rounded-xl px-2 transition-colors cursor-pointer"
                    >
                      <div
                        className={cn(
                          "flex h-11 w-11 shrink-0 items-center justify-center rounded-xl dark:bg-opacity-40",
                          item.isTeacher
                            ? "bg-secondary-50 text-secondary-600 dark:bg-secondary-900 dark:text-secondary-400"
                            : "bg-primary-50 text-primary-600 dark:bg-primary-950 dark:text-primary-400",
                        )}
                      >
                        {item.isTeacher ? (
                          <GraduationCap className="h-5 w-5" />
                        ) : (
                          <MessageSquare className="h-5 w-5" />
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center justify-between gap-2">
                          <p className="truncate text-sm font-semibold text-slate-900 dark:text-slate-100">
                            {item.title}
                          </p>
                          <span className="shrink-0 text-xs text-slate-400 dark:text-slate-500 flex items-center gap-1 whitespace-nowrap">
                            <Calendar className="h-3 w-3" />
                            {formatRelativeTime(item.sortTime)}
                          </span>
                        </div>
                        <p className="mt-0.5 truncate text-sm text-slate-600 dark:text-slate-400">
                          {truncateText(item.preview, 120)}
                        </p>
                        <div className="mt-2 flex items-center gap-2 text-xs">
                          <span className="chip bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-400">
                            {item.isTeacher ? "AI Teacher" : "AI Chat"}
                          </span>
                          <span className="text-slate-500 dark:text-slate-400">
                            {item.messageCount} turns
                          </span>
                        </div>
                      </div>
                      <div className="flex shrink-0 items-center gap-1" onClick={(e) => e.stopPropagation()}>
                        {item._kind === "chat" && (
                          <Button
                            variant="ghost"
                            size="icon"
                            aria-label={`Rename ${item.title}`}
                            onClick={() => {
                              setRenamingItem(item);
                              setRenameValue(item.title || "");
                            }}
                          >
                            <Edit2 className="h-4 w-4 text-slate-500" />
                          </Button>
                        )}
                        <Button
                          variant="ghost"
                          size="icon"
                          aria-label={`Delete ${item.title}`}
                          onClick={() => setDeletingItem(item)}
                        >
                          <Trash2 className="h-4 w-4 text-danger-500" />
                        </Button>
                        <ChevronRight className="h-4 w-4 text-slate-400" />
                      </div>
                    </div>
                  </li>
                ))}
              </ul>

              {(visibleCount < filtered.length || hasMoreServer) && (
                <div className="flex justify-center pt-2">
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      if (visibleCount < filtered.length) {
                        setVisibleCount((c) => c + 20);
                      } else {
                        handleLoadMoreServer();
                      }
                    }}
                  >
                    Load More Conversations
                  </Button>
                </div>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* Rename Modal */}
      {renamingItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <form
            onSubmit={handleRenameSubmit}
            className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-6 space-y-4 shadow-xl"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-bold text-slate-900 dark:text-white">Rename Conversation</h3>
              <button type="button" onClick={() => setRenamingItem(null)}>
                <X className="h-5 w-5 text-slate-400" />
              </button>
            </div>
            <input
              type="text"
              required
              value={renameValue}
              onChange={(e) => setRenameValue(e.target.value)}
              className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-sm text-slate-900 dark:text-white"
            />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setRenamingItem(null)}>
                Cancel
              </Button>
              <Button type="submit" variant="primary">
                Save Title
              </Button>
            </div>
          </form>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {deletingItem && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-6 space-y-4 shadow-xl">
            <h3 className="text-lg font-bold text-slate-900 dark:text-white">Delete Conversation?</h3>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Permanently remove &ldquo;{deletingItem.title}&rdquo;? This cannot be undone.
            </p>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setDeletingItem(null)}>
                Cancel
              </Button>
              <Button variant="primary" className="bg-rose-600 hover:bg-rose-700" onClick={handleConfirmDelete}>
                Delete
              </Button>
            </div>
          </div>
        </div>
      )}
    </motion.div>
  );
};
