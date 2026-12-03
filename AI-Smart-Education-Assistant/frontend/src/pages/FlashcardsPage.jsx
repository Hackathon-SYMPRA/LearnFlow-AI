import React, { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import {
  Sparkles,
  Layers,
  Bookmark,
  Search,
  X,
  Shuffle,
  RotateCcw,
  ChevronLeft,
  ChevronRight,
  Download,
  Edit3,
  Trash2,
  RefreshCw,
  Check,
  MessageSquare,
  HelpCircle,
  GraduationCap,
  FileText,
  Clock,
  FolderOpen,
  LayoutGrid,
  SquareStack,
  Ban,
} from "lucide-react";
import { Card, CardContent } from "@/components/ui/Card";
import { NoFlashcards } from "@/components/ui/EmptyState";
import { Button } from "@/components/ui/Button";
import { toast } from "sonner";
import {
  flashcardService,
  documentService,
  subjectService,
  noteService,
  searchService,
} from "../services";
import { useAuth } from "@/contexts/AuthContext";
import { useApp } from "@/contexts/AppContext";
import { useSympraVoice } from "@/contexts/SympraVoiceContext";

const unwrap = (res) => res?.data?.data ?? res?.data ?? res;

const MASTERY_STYLES = {
  new: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
  learning: "bg-blue-100 text-blue-700 dark:bg-blue-900/30 dark:text-blue-300",
  difficult: "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-300",
  mastered: "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-300",
};

const DIFFICULTY_STYLES = {
  easy: "text-emerald-700 bg-emerald-100 dark:bg-emerald-900/30 dark:text-emerald-300",
  hard: "text-rose-700 bg-rose-100 dark:bg-rose-900/30 dark:text-rose-300",
  medium: "text-amber-700 bg-amber-100 dark:bg-amber-900/30 dark:text-amber-300",
};

const FlashcardFlipView = ({
  card,
  isFlipped,
  onFlip,
  onToggleBookmark,
  onEdit,
  onDelete,
  onRegenerate,
  onRate,
  isRating,
  onOpenSource,
}) => {
  const diffKey = String(card.difficulty || "medium").toLowerCase();
  const masteryKey = String(card.mastery_state || "new").toLowerCase();
  const isBookmarked = Boolean(card.is_bookmarked ?? card.bookmarked);

  return (
    <div className="space-y-4">
      <div
        role="button"
        tabIndex={0}
        aria-label={isFlipped ? "Flashcard answer side, click to flip" : "Flashcard question side, click to flip"}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            onFlip();
          }
        }}
        className="relative w-full min-h-[290px] sm:min-h-[320px] cursor-pointer select-none"
        style={{ perspective: "1200px" }}
        onClick={onFlip}
      >
        <motion.div
          className="w-full min-h-[290px] sm:min-h-[320px] relative"
          initial={false}
          animate={{ rotateY: isFlipped ? 180 : 0 }}
          transition={{ duration: 0.45, type: "spring", stiffness: 250, damping: 22 }}
          style={{ transformStyle: "preserve-3d" }}
        >
          {/* FRONT: Question */}
          <div
            className="absolute inset-0 w-full h-full bg-white dark:bg-slate-900 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-md p-6 flex flex-col justify-between"
            style={{ backfaceVisibility: "hidden" }}
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-medium text-slate-500 uppercase tracking-wider flex items-center gap-1">
                  <Layers className="h-3.5 w-3.5" />
                  {card.subject || card.deck_name || "General"}
                </span>
                <span className={`text-xs font-semibold px-2 py-0.5 rounded-md ${DIFFICULTY_STYLES[diffKey] || DIFFICULTY_STYLES.medium}`}>
                  {card.difficulty || "Medium"}
                </span>
                <span className={`text-xs font-semibold px-2 py-0.5 rounded-md capitalize ${MASTERY_STYLES[masteryKey] || MASTERY_STYLES.new}`}>
                  {masteryKey}
                </span>
                {card.interval_days > 0 && (
                  <span className="text-[11px] text-slate-400 flex items-center gap-1">
                    <Clock className="h-3 w-3" /> {card.interval_days}d interval
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                <button
                  type="button"
                  onClick={() => onEdit(card)}
                  aria-label="Edit flashcard"
                  className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800 dark:hover:text-slate-200"
                >
                  <Edit3 className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={() => onRegenerate(card)}
                  aria-label="Regenerate flashcard"
                  className="p-1.5 rounded-lg text-slate-400 hover:text-primary-600 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  <RefreshCw className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={() => onDelete(card)}
                  aria-label="Delete flashcard"
                  className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  onClick={() => onToggleBookmark(card, !isBookmarked)}
                  aria-label={isBookmarked ? "Remove bookmark" : "Bookmark card"}
                  className={`p-1.5 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 ${isBookmarked ? "text-primary-500" : "text-slate-400"}`}
                >
                  <Bookmark className="h-4 w-4" fill={isBookmarked ? "currentColor" : "none"} />
                </button>
              </div>
            </div>

            <div className="flex-1 flex items-center justify-center text-center px-3 py-4 overflow-y-auto">
              <h3 className="text-lg sm:text-xl font-semibold text-slate-900 dark:text-slate-100 leading-relaxed">
                {card.question || card.front || "Question"}
              </h3>
            </div>

            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>{card.topic ? `Topic: ${card.topic}` : card.deck_name || "General Deck"}</span>
              <span>Click card or press Space to reveal answer</span>
            </div>
          </div>

          {/* BACK: Answer */}
          <div
            className="absolute inset-0 w-full h-full bg-primary-50 dark:bg-primary-950/40 rounded-2xl border border-primary-200 dark:border-primary-800 shadow-md p-6 flex flex-col justify-between"
            style={{ transform: "rotateY(180deg)", backfaceVisibility: "hidden" }}
          >
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-primary-700 dark:text-primary-300 uppercase tracking-wider">
                Answer · Reviews: {card.review_count || 0}
              </span>
              {card.document_id && (
                <button
                  type="button"
                  onClick={(e) => {
                    e.stopPropagation();
                    onOpenSource(card.document_id);
                  }}
                  className="text-xs text-primary-600 dark:text-primary-300 hover:underline flex items-center gap-1"
                >
                  <FileText className="h-3.5 w-3.5" /> View Source Document
                </button>
              )}
            </div>

            <div className="flex-1 flex flex-col items-center justify-center text-center px-3 py-4 overflow-y-auto space-y-3">
              <p className="text-base sm:text-lg text-slate-800 dark:text-slate-100 leading-relaxed">
                {card.answer || card.back || "Answer"}
              </p>
              {card.source_excerpt && (
                <p className="text-xs italic text-slate-500 dark:text-slate-400 max-w-xl bg-white/60 dark:bg-slate-900/50 rounded-lg px-3 py-2 border border-primary-100 dark:border-primary-900/40">
                  Source excerpt: &ldquo;{card.source_excerpt}&rdquo;
                </p>
              )}
            </div>

            <p className="text-xs text-center text-slate-500 dark:text-slate-400">
              Rate recall below (Keys 1–4) or click to flip back
            </p>
          </div>
        </motion.div>
      </div>

      {/* Spaced-repetition rating bar shown cleanly after flip */}
      {isFlipped && (
        <div className="rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-4 flex flex-col sm:flex-row items-center justify-between gap-3">
          <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
            How well did you recall this? (SM-2 Spaced Repetition)
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Button
              size="sm"
              variant="outline"
              disabled={isRating}
              onClick={() => onRate(card, 1, "Again")}
              className="border-rose-300 text-rose-600 hover:bg-rose-50 dark:border-rose-800 dark:text-rose-300 dark:hover:bg-rose-950/30"
            >
              1 · Again (Need Review)
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={isRating}
              onClick={() => onRate(card, 2, "Hard")}
              className="border-amber-300 text-amber-700 hover:bg-amber-50 dark:border-amber-800 dark:text-amber-300 dark:hover:bg-amber-950/30"
            >
              2 · Hard (+1d)
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={isRating}
              onClick={() => onRate(card, 4, "Good")}
              className="border-blue-300 text-blue-700 hover:bg-blue-50 dark:border-blue-800 dark:text-blue-300 dark:hover:bg-blue-950/30"
            >
              3 · Good (Known)
            </Button>
            <Button
              size="sm"
              variant="primary"
              disabled={isRating}
              onClick={() => onRate(card, 5, "Easy")}
            >
              4 · Easy (Master)
            </Button>
          </div>
        </div>
      )}
    </div>
  );
};

export const FlashcardsPage = () => {
  const navigate = useNavigate();
  const { user } = useAuth();
  const { appSettings, invalidateScope } = useApp();
  const { currentTask, completeTask, speak } = useSympraVoice();

  const userKey = user?.id || user?._id || "anon";
  const progressStorageKey = `edumind_fc_progress_${userKey}`;

  const [documents, setDocuments] = useState([]);
  const [notes, setNotes] = useState([]);
  const [subjects, setSubjects] = useState([]);
  const [flashcards, setFlashcards] = useState([]);
  const [decks, setDecks] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [isDocumentsLoaded, setIsDocumentsLoaded] = useState(false);

  // Generation controls
  const [docSearchQuery, setDocSearchQuery] = useState("");
  const [searchMatchDocIds, setSearchMatchDocIds] = useState(null);
  const [selectedDocIds, setSelectedDocIds] = useState([]);
  const [selectedNoteId, setSelectedNoteId] = useState("");
  const [topicInput, setTopicInput] = useState("");
  const [chapterInput, setChapterInput] = useState("");
  const [subjectInput, setSubjectInput] = useState("");
  const [deckNameInput, setDeckNameInput] = useState("");
  const [numCards, setNumCards] = useState(6);
  const [difficulty, setDifficulty] = useState("Medium");
  const [language, setLanguage] = useState(appSettings?.language || "English");
  const [isGenerating, setIsGenerating] = useState(false);
  const abortRef = useRef(null);

  // Study / Filter controls
  const [viewMode, setViewMode] = useState("study"); // "study" | "grid"
  const [activeDeck, setActiveDeck] = useState("ALL");
  const [statusFilter, setStatusFilter] = useState("all"); // "all" | "due" | "difficult" | "new" | "mastered"
  const [cardSearch, setCardSearch] = useState("");
  const [sortOrder, setSortOrder] = useState("created_date");
  const [isShuffled, setIsShuffled] = useState(false);
  const [shuffledOrderIds, setShuffledOrderIds] = useState([]);
  const [currentIndex, setCurrentIndex] = useState(0);
  const [isFlipped, setIsFlipped] = useState(false);
  const [isRating, setIsRating] = useState(false);
  const [visibleGridCount, setVisibleGridCount] = useState(24);

  // Modals
  const [editingCard, setEditingCard] = useState(null);
  const [editForm, setEditForm] = useState({ question: "", answer: "", difficulty: "Medium", topic: "", deck_name: "" });
  const [deletingCard, setDeletingCard] = useState(null);
  const [renamingDeck, setRenamingDeck] = useState(null);
  const [newDeckNameModal, setNewDeckNameModal] = useState("");
  const [deletingDeck, setDeletingDeck] = useState(null);

  const taskHandledRef = useRef(null);
  const selectedDocIdsRef = useRef(selectedDocIds);
  useEffect(() => {
    selectedDocIdsRef.current = selectedDocIds;
  }, [selectedDocIds]);

  useEffect(() => {
    if (appSettings?.language) {
      setLanguage(appSettings.language);
    }
  }, [appSettings?.language]);

  // Restore saved deck/filter/index on reload
  useEffect(() => {
    try {
      const saved = localStorage.getItem(progressStorageKey);
      if (saved) {
        const parsed = JSON.parse(saved);
        if (parsed.activeDeck) setActiveDeck(parsed.activeDeck);
        if (parsed.statusFilter) setStatusFilter(parsed.statusFilter);
        if (typeof parsed.currentIndex === "number" && parsed.currentIndex >= 0) {
          setCurrentIndex(parsed.currentIndex);
        }
      }
    } catch {
      // ignore invalid localStorage
    }
  }, [progressStorageKey]);

  useEffect(() => {
    try {
      localStorage.setItem(
        progressStorageKey,
        JSON.stringify({ activeDeck, statusFilter, currentIndex }),
      );
    } catch {
      // ignore storage quota errors
    }
  }, [progressStorageKey, activeDeck, statusFilter, currentIndex]);

  const loadAllData = useCallback(async () => {
    setIsLoading(true);
    setLoadError(null);
    const [docsRes, cardsRes, decksRes, subjRes, notesRes] = await Promise.allSettled([
      documentService.list(),
      flashcardService.list({ limit: 500 }),
      flashcardService.listDecks(),
      subjectService.list(),
      noteService.list({ limit: 100 }),
    ]);

    if (docsRes.status === "fulfilled") {
      const docs = unwrap(docsRes.value);
      setDocuments(Array.isArray(docs) ? docs : []);
    } else {
      setLoadError("Failed to load study documents");
      toast.error("Failed to load documents");
    }

    if (cardsRes.status === "fulfilled") {
      const cards = unwrap(cardsRes.value);
      setFlashcards(Array.isArray(cards) ? cards : []);
    } else {
      setLoadError((prev) => prev || "Failed to load flashcards");
    }

    if (decksRes.status === "fulfilled") {
      const dk = unwrap(decksRes.value);
      setDecks(Array.isArray(dk) ? dk : []);
    }

    if (subjRes.status === "fulfilled") {
      const sb = unwrap(subjRes.value);
      setSubjects(Array.isArray(sb) ? sb : []);
    }

    if (notesRes.status === "fulfilled") {
      const nr = unwrap(notesRes.value);
      const list = Array.isArray(nr?.items) ? nr.items : Array.isArray(nr) ? nr : [];
      setNotes(list);
    }

    setIsLoading(false);
    setIsDocumentsLoaded(true);
  }, []);

  useEffect(() => {
    loadAllData();
  }, [loadAllData]);

  // Debounced live document keyword search (name + subject + backend /search extracted content)
  useEffect(() => {
    const q = docSearchQuery.trim();
    if (!q) {
      setSearchMatchDocIds(null);
      return;
    }
    const timer = setTimeout(async () => {
      try {
        const res = await searchService.global(q);
        const foundDocs = unwrap(res)?.documents || [];
        setSearchMatchDocIds(new Set(foundDocs.map((d) => String(d.id || d._id))));
      } catch {
        setSearchMatchDocIds(null);
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [docSearchQuery]);

  const completedDocuments = useMemo(
    () => documents.filter((d) => d.processing_status === "Completed"),
    [documents],
  );
  const pendingOrFailedCount = documents.length - completedDocuments.length;

  const subjectNameMap = useMemo(() => {
    const map = {};
    for (const s of subjects) {
      map[String(s.id || s._id)] = s.subject_name;
    }
    return map;
  }, [subjects]);

  const filteredDocuments = useMemo(() => {
    const q = docSearchQuery.trim().toLowerCase();
    if (!q) return completedDocuments;
    return completedDocuments.filter((d) => {
      const did = String(d.id || d._id);
      const name = (d.original_name || d.file_name || "").toLowerCase();
      const subj = (subjectNameMap[String(d.subject_id || "")] || d.subject || "").toLowerCase();
      return name.includes(q) || subj.includes(q) || (searchMatchDocIds && searchMatchDocIds.has(did));
    });
  }, [completedDocuments, docSearchQuery, searchMatchDocIds, subjectNameMap]);

  const toggleDocSelection = (docId) => {
    setSelectedDocIds((prev) =>
      prev.includes(docId) ? prev.filter((x) => x !== docId) : [...prev, docId],
    );
  };

  // Filtered + Sorted + Optional Shuffle study queue
  const filteredCards = useMemo(() => {
    let list = [...flashcards];
    if (activeDeck !== "ALL") {
      list = list.filter((c) => (c.deck_name || "General Deck") === activeDeck);
    }
    if (statusFilter === "due") {
      list = list.filter((c) => c.is_due);
    } else if (statusFilter !== "all") {
      list = list.filter((c) => (c.mastery_state || "new") === statusFilter);
    }
    if (cardSearch.trim()) {
      const kw = cardSearch.trim().toLowerCase();
      list = list.filter(
        (c) =>
          (c.question || "").toLowerCase().includes(kw) ||
          (c.answer || "").toLowerCase().includes(kw) ||
          (c.topic || "").toLowerCase().includes(kw) ||
          (c.deck_name || "").toLowerCase().includes(kw),
      );
    }
    list.sort((a, b) => {
      if (sortOrder === "last_reviewed") {
        return String(b.last_reviewed || "").localeCompare(String(a.last_reviewed || ""));
      }
      if (sortOrder === "next_review_date") {
        return String(a.next_review_date || "").localeCompare(String(b.next_review_date || ""));
      }
      return String(b.created_date || "").localeCompare(String(a.created_date || ""));
    });
    if (isShuffled && shuffledOrderIds.length > 0) {
      const rank = new Map(shuffledOrderIds.map((id, i) => [id, i]));
      list.sort((a, b) => (rank.get(a.id || a._id) ?? 9999) - (rank.get(b.id || b._id) ?? 9999));
    }
    return list;
  }, [flashcards, activeDeck, statusFilter, cardSearch, sortOrder, isShuffled, shuffledOrderIds]);

  const safeIndex = filteredCards.length > 0 ? Math.min(currentIndex, filteredCards.length - 1) : 0;
  const currentCard = filteredCards[safeIndex] || null;

  const statsSummary = useMemo(() => {
    const scope = activeDeck === "ALL" ? flashcards : flashcards.filter((c) => (c.deck_name || "General Deck") === activeDeck);
    return {
      total: scope.length,
      due: scope.filter((c) => c.is_due).length,
      difficult: scope.filter((c) => c.mastery_state === "difficult").length,
      learning: scope.filter((c) => c.mastery_state === "learning").length,
      mastered: scope.filter((c) => c.mastery_state === "mastered").length,
    };
  }, [flashcards, activeDeck]);

  const handleToggleShuffle = () => {
    if (!isShuffled) {
      const ids = filteredCards.map((c) => c.id || c._id);
      for (let i = ids.length - 1; i > 0; i--) {
        const j = Math.floor(Math.random() * (i + 1));
        [ids[i], ids[j]] = [ids[j], ids[i]];
      }
      setShuffledOrderIds(ids);
      setIsShuffled(true);
    } else {
      setIsShuffled(false);
    }
    setCurrentIndex(0);
    setIsFlipped(false);
  };

  const handleRestartDeck = () => {
    setCurrentIndex(0);
    setIsFlipped(false);
  };

  const handleCancelGenerate = () => {
    if (abortRef.current) {
      abortRef.current.abort();
      abortRef.current = null;
      setIsGenerating(false);
      toast.info("Flashcard generation cancelled");
    }
  };

  const handleGenerate = useCallback(
    async (overrideDocIds = null) => {
      const docIds = overrideDocIds !== null ? overrideDocIds : selectedDocIdsRef.current;
      const cleanTopic = topicInput.trim();
      const cleanChapter = chapterInput.trim();

      if (docIds.length === 0 && !selectedNoteId && !cleanTopic && !cleanChapter) {
        toast.error("Select at least one completed document, a saved note, or enter a topic.");
        return;
      }

      const controller = new AbortController();
      abortRef.current = controller;
      setIsGenerating(true);

      const idemKey =
        typeof crypto !== "undefined" && crypto.randomUUID
          ? crypto.randomUUID()
          : `fc_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`;

      try {
        const response = await flashcardService.generate(
          docIds,
          {
            note_id: selectedNoteId || undefined,
            topic: cleanTopic || undefined,
            chapter: cleanChapter || undefined,
            subject: subjectInput.trim() || undefined,
            deck_name: deckNameInput.trim() || undefined,
            num_flashcards: Number(numCards) || 6,
            difficulty,
            language,
            idempotency_key: idemKey,
          },
          { signal: controller.signal },
        );

        const payload = unwrap(response);
        const generated = payload?.flashcards || [];
        const targetDeck = payload?.deck_name;

        if (Array.isArray(generated) && generated.length > 0) {
          setFlashcards((prev) => {
            const seenIds = new Set(generated.map((c) => c.id || c._id));
            return [...generated, ...prev.filter((c) => !seenIds.has(c.id || c._id))];
          });
          if (targetDeck) {
            setActiveDeck(targetDeck);
          }
          setStatusFilter("all");
          setCurrentIndex(0);
          setIsFlipped(false);
          const skipped = payload?.skipped_duplicates || 0;
          toast.success(
            skipped > 0
              ? `Added ${generated.length} cards (${skipped} duplicates skipped)`
              : `Generated ${generated.length} flashcards!`,
          );
          const decksRes = await flashcardService.listDecks();
          const dk = unwrap(decksRes);
          if (Array.isArray(dk)) setDecks(dk);
          invalidateScope("flashcards");
          invalidateScope("analytics");
          if (currentTask && currentTask.intent === "GENERATE_FLASHCARDS") {
            speak("Your flashcards are ready to review.");
          }
        } else {
          toast.info(response?.message || "No new unique cards were created (already in deck).");
        }
      } catch (err) {
        if (err?.name !== "CanceledError" && err?.name !== "AbortError") {
          toast.error(err?.message || "Failed to generate flashcards");
        }
      } finally {
        abortRef.current = null;
        setIsGenerating(false);
        if (currentTask && currentTask.intent === "GENERATE_FLASHCARDS") {
          completeTask();
        }
      }
    },
    [
      topicInput,
      chapterInput,
      selectedNoteId,
      subjectInput,
      deckNameInput,
      numCards,
      difficulty,
      language,
      currentTask,
      completeTask,
      speak,
      invalidateScope,
    ],
  );

  useEffect(() => {
    if (currentTask && currentTask.intent === "GENERATE_FLASHCARDS" && isDocumentsLoaded) {
      if (taskHandledRef.current === currentTask.timestamp) return;
      taskHandledRef.current = currentTask.timestamp;
      let ids = selectedDocIdsRef.current;
      if (ids.length === 0 && completedDocuments.length > 0) {
        const firstId = completedDocuments[0].id || completedDocuments[0]._id;
        ids = [firstId];
        setSelectedDocIds(ids);
      }
      const timer = setTimeout(() => {
        handleGenerate(ids);
      }, 400);
      return () => clearTimeout(timer);
    }
  }, [currentTask, completedDocuments, isDocumentsLoaded, handleGenerate]);

  const handleToggleBookmark = async (card, nextState) => {
    const cardId = card.id || card._id;
    if (!cardId) return;
    try {
      await flashcardService.update(cardId, { is_bookmarked: nextState });
      setFlashcards((prev) =>
        prev.map((c) => ((c.id || c._id) === cardId ? { ...c, is_bookmarked: nextState, bookmarked: nextState } : c)),
      );
    } catch {
      toast.error("Failed to update bookmark");
    }
  };

  const handleRateCard = useCallback(
    async (card, quality, label) => {
      const cardId = card.id || card._id;
      if (!cardId || isRating) return;
      setIsRating(true);
      try {
        const res = await flashcardService.review(cardId, { quality, rating: label });
        const updated = unwrap(res);
        setFlashcards((prev) =>
          prev.map((c) => ((c.id || c._id) === cardId ? { ...c, ...updated } : c)),
        );
        invalidateScope("flashcards");
        invalidateScope("analytics");
        setIsFlipped(false);
        setCurrentIndex((prev) => (prev + 1 < filteredCards.length ? prev + 1 : 0));
      } catch (err) {
        toast.error(err?.message || "Failed to save review");
      } finally {
        setIsRating(false);
      }
    },
    [isRating, filteredCards.length, invalidateScope],
  );

  const openEditModal = (card) => {
    setEditingCard(card);
    setEditForm({
      question: card.question || "",
      answer: card.answer || "",
      difficulty: card.difficulty || "Medium",
      topic: card.topic || "",
      deck_name: card.deck_name || "General Deck",
    });
  };

  const handleSaveEdit = async (e) => {
    e.preventDefault();
    if (!editingCard) return;
    const cardId = editingCard.id || editingCard._id;
    try {
      const res = await flashcardService.update(cardId, editForm);
      const updated = unwrap(res);
      setFlashcards((prev) =>
        prev.map((c) => ((c.id || c._id) === cardId ? { ...c, ...updated } : c)),
      );
      toast.success("Flashcard updated");
      setEditingCard(null);
    } catch (err) {
      toast.error(err?.message || "Failed to update flashcard");
    }
  };

  const handleConfirmDeleteCard = async () => {
    if (!deletingCard) return;
    const cardId = deletingCard.id || deletingCard._id;
    try {
      await flashcardService.remove(cardId);
      setFlashcards((prev) => prev.filter((c) => (c.id || c._id) !== cardId));
      setDeletingCard(null);
      setIsFlipped(false);
      toast.success("Flashcard deleted");
      invalidateScope("flashcards");
      invalidateScope("analytics");
    } catch (err) {
      toast.error(err?.message || "Failed to delete flashcard");
    }
  };

  const handleRegenerateCard = async (card) => {
    const cardId = card.id || card._id;
    try {
      const res = await flashcardService.regenerate(cardId);
      const updated = unwrap(res);
      setFlashcards((prev) =>
        prev.map((c) => ((c.id || c._id) === cardId ? { ...c, ...updated } : c)),
      );
      toast.success("Flashcard regenerated");
    } catch (err) {
      toast.error(err?.message || "Failed to regenerate flashcard");
    }
  };

  const handleRenameDeckSubmit = async (e) => {
    e.preventDefault();
    if (!renamingDeck || !newDeckNameModal.trim()) return;
    try {
      await flashcardService.renameDeck(renamingDeck, newDeckNameModal.trim());
      setFlashcards((prev) =>
        prev.map((c) =>
          (c.deck_name || "General Deck") === renamingDeck ? { ...c, deck_name: newDeckNameModal.trim() } : c,
        ),
      );
      setDecks((prev) =>
        prev.map((d) => (d.deck_name === renamingDeck ? { ...d, deck_name: newDeckNameModal.trim() } : d)),
      );
      if (activeDeck === renamingDeck) setActiveDeck(newDeckNameModal.trim());
      setRenamingDeck(null);
      toast.success("Deck renamed");
    } catch (err) {
      toast.error(err?.message || "Failed to rename deck");
    }
  };

  const handleDeleteDeckConfirm = async () => {
    if (!deletingDeck) return;
    try {
      await flashcardService.deleteDeck(deletingDeck);
      setFlashcards((prev) => prev.filter((c) => (c.deck_name || "General Deck") !== deletingDeck));
      setDecks((prev) => prev.filter((d) => d.deck_name !== deletingDeck));
      if (activeDeck === deletingDeck) setActiveDeck("ALL");
      setDeletingDeck(null);
      toast.success("Deck deleted");
      invalidateScope("flashcards");
      invalidateScope("analytics");
    } catch (err) {
      toast.error(err?.message || "Failed to delete deck");
    }
  };

  const handleExportCsv = async () => {
    try {
      const blob = await flashcardService.exportCsv(activeDeck === "ALL" ? null : activeDeck);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = activeDeck === "ALL" ? "flashcards.csv" : `${activeDeck.replace(/\s+/g, "_")}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success("Flashcards exported to CSV");
    } catch {
      toast.error("Failed to export flashcards");
    }
  };

  // Keyboard shortcuts for Study Mode (Space = Flip, Arrows = Nav, 1-4 = Rate)
  useEffect(() => {
    if (viewMode !== "study" || !currentCard || editingCard || deletingCard || renamingDeck || deletingDeck) {
      return;
    }
    const onKeyDown = (e) => {
      const tag = (e.target?.tagName || "").toLowerCase();
      if (["input", "textarea", "select"].includes(tag)) return;
      if (e.code === "Space") {
        e.preventDefault();
        setIsFlipped((f) => !f);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        setIsFlipped(false);
        setCurrentIndex((prev) => (prev + 1 < filteredCards.length ? prev + 1 : 0));
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        setIsFlipped(false);
        setCurrentIndex((prev) => (prev > 0 ? prev - 1 : Math.max(0, filteredCards.length - 1)));
      } else if (isFlipped) {
        if (e.key === "1") handleRateCard(currentCard, 1, "Again");
        if (e.key === "2") handleRateCard(currentCard, 2, "Hard");
        if (e.key === "3") handleRateCard(currentCard, 4, "Good");
        if (e.key === "4") handleRateCard(currentCard, 5, "Easy");
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [viewMode, currentCard, isFlipped, filteredCards.length, editingCard, deletingCard, renamingDeck, deletingDeck, handleRateCard]);

  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 pb-16">
      {/* Header */}
      <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
            <Layers className="h-6 w-6 text-primary-500" />
            Spaced-Repetition Flashcards
          </h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            SM-2 adaptive review queue from your completed documents, saved notes, and topics
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            variant={viewMode === "study" ? "primary" : "outline"}
            size="sm"
            leftIcon={<SquareStack className="h-4 w-4" />}
            onClick={() => setViewMode("study")}
          >
            Study Deck
          </Button>
          <Button
            variant={viewMode === "grid" ? "primary" : "outline"}
            size="sm"
            leftIcon={<LayoutGrid className="h-4 w-4" />}
            onClick={() => setViewMode("grid")}
          >
            All Cards ({filteredCards.length})
          </Button>
          {flashcards.length > 0 && (
            <Button variant="outline" size="sm" leftIcon={<Download className="h-4 w-4" />} onClick={handleExportCsv}>
              Export CSV
            </Button>
          )}
          <Button
            variant="primary"
            size="sm"
            leftIcon={
              isGenerating ? (
                <div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
              ) : (
                <Sparkles className="h-4 w-4" />
              )
            }
            onClick={() => handleGenerate()}
            disabled={isGenerating}
          >
            {isGenerating ? "Generating..." : "Generate Flashcards"}
          </Button>
          {isGenerating && (
            <Button variant="outline" size="sm" leftIcon={<Ban className="h-4 w-4" />} onClick={handleCancelGenerate}>
              Cancel
            </Button>
          )}
        </div>
      </div>

      {/* Stats Strip */}
      <div className="grid grid-cols-2 sm:grid-cols-5 gap-3">
        {[
          { key: "all", label: "Total Cards", count: statsSummary.total },
          { key: "due", label: "Due Today", count: statsSummary.due },
          { key: "learning", label: "Learning", count: statsSummary.learning },
          { key: "difficult", label: "Need Review", count: statsSummary.difficult },
          { key: "mastered", label: "Mastered", count: statsSummary.mastered },
        ].map((st) => (
          <button
            key={st.key}
            type="button"
            onClick={() => {
              setStatusFilter(st.key);
              setCurrentIndex(0);
              setIsFlipped(false);
            }}
            className={`rounded-xl border p-3 text-left transition-colors ${
              statusFilter === st.key
                ? "border-primary-500 bg-primary-50/70 dark:bg-primary-950/30"
                : "border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 hover:border-slate-300"
            }`}
          >
            <div className="text-xs text-slate-500 dark:text-slate-400">{st.label}</div>
            <div className="text-xl font-bold text-slate-900 dark:text-white">{st.count}</div>
          </button>
        ))}
      </div>

      {/* Generator Source & Options Card */}
      <Card>
        <CardContent className="pt-5 space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Multi-doc Search + Picker */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <label className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  Completed Study Documents ({selectedDocIds.length} selected)
                </label>
                {pendingOrFailedCount > 0 && (
                  <span className="text-[11px] text-amber-600 dark:text-amber-400">
                    {pendingOrFailedCount} processing/failed hidden
                  </span>
                )}
              </div>
              <div className="relative">
                <Search className="h-4 w-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={docSearchQuery}
                  onChange={(e) => setDocSearchQuery(e.target.value)}
                  placeholder="Search documents by name, subject, or content..."
                  aria-label="Search study documents"
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 pl-9 pr-9 py-2 text-sm text-slate-900 dark:text-white focus:border-primary-500 focus:outline-none"
                />
                {docSearchQuery && (
                  <button
                    type="button"
                    aria-label="Clear document search"
                    onClick={() => setDocSearchQuery("")}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                  >
                    <X className="h-4 w-4" />
                  </button>
                )}
              </div>
              <div className="max-h-36 overflow-y-auto rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/50 dark:bg-slate-900/40 p-2 space-y-1">
                {filteredDocuments.length === 0 ? (
                  <p className="text-xs text-slate-500 text-center py-4">
                    {docSearchQuery.trim()
                      ? `No completed documents match "${docSearchQuery.trim()}". Clear search to see all.`
                      : "No completed documents uploaded yet. You can still generate from a saved note or topic."}
                  </p>
                ) : (
                  filteredDocuments.map((doc) => {
                    const did = doc.id || doc._id;
                    const checked = selectedDocIds.includes(did);
                    return (
                      <label
                        key={did}
                        className={`flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-sm cursor-pointer transition-colors ${
                          checked
                            ? "bg-primary-50 dark:bg-primary-900/30 text-primary-700 dark:text-primary-200"
                            : "hover:bg-white dark:hover:bg-slate-800 text-slate-700 dark:text-slate-300"
                        }`}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleDocSelection(did)}
                          className="rounded border-slate-300 text-primary-600 focus:ring-primary-500"
                        />
                        <span className="truncate flex-1">{doc.original_name || doc.file_name}</span>
                        {doc.subject_id && subjectNameMap[String(doc.subject_id)] && (
                          <span className="text-[11px] px-1.5 py-0.5 rounded bg-slate-200/70 dark:bg-slate-700 text-slate-600 dark:text-slate-300">
                            {subjectNameMap[String(doc.subject_id)]}
                          </span>
                        )}
                      </label>
                    );
                  })
                )}
              </div>
            </div>

            {/* Topic / Note / Options */}
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">
                  Saved Note (Optional)
                </label>
                <select
                  value={selectedNoteId}
                  onChange={(e) => setSelectedNoteId(e.target.value)}
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-sm text-slate-900 dark:text-white"
                >
                  <option value="">None</option>
                  {notes.map((n) => (
                    <option key={n.id || n._id} value={n.id || n._id}>
                      {n.title}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">
                  Deck Name
                </label>
                <input
                  type="text"
                  value={deckNameInput}
                  onChange={(e) => setDeckNameInput(e.target.value)}
                  placeholder="e.g., Organic Chemistry Ch. 3"
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-sm text-slate-900 dark:text-white"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">
                  Topic / Chapter Focus
                </label>
                <input
                  type="text"
                  value={topicInput || chapterInput}
                  onChange={(e) => {
                    setTopicInput(e.target.value);
                    setChapterInput("");
                  }}
                  placeholder="e.g., Thermodynamics / Chapter 4"
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-sm text-slate-900 dark:text-white"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">
                  Subject
                </label>
                <input
                  type="text"
                  list="flashcard-subject-options"
                  value={subjectInput}
                  onChange={(e) => setSubjectInput(e.target.value)}
                  placeholder="Select or type subject"
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-sm text-slate-900 dark:text-white"
                />
                <datalist id="flashcard-subject-options">
                  {subjects.map((s) => (
                    <option key={s.id || s._id} value={s.subject_name} />
                  ))}
                </datalist>
              </div>
              <div className="grid grid-cols-3 gap-2 sm:col-span-2">
                <div>
                  <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">
                    Cards
                  </label>
                  <select
                    value={numCards}
                    onChange={(e) => setNumCards(Number(e.target.value))}
                    aria-label="Number of flashcards"
                    className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-2 text-sm text-slate-900 dark:text-white"
                  >
                    {[3, 5, 6, 10, 15, 20].map((n) => (
                      <option key={n} value={n}>
                        {n} cards
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">
                    Difficulty
                  </label>
                  <select
                    value={difficulty}
                    onChange={(e) => setDifficulty(e.target.value)}
                    aria-label="Flashcard difficulty"
                    className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-2 text-sm text-slate-900 dark:text-white"
                  >
                    <option value="Easy">Easy</option>
                    <option value="Medium">Medium</option>
                    <option value="Hard">Hard</option>
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-slate-500 dark:text-slate-400 mb-1">
                    Language
                  </label>
                  <select
                    value={language}
                    onChange={(e) => setLanguage(e.target.value)}
                    aria-label="Flashcard language"
                    className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-2 text-sm text-slate-900 dark:text-white"
                  >
                    <option value="English">English</option>
                    <option value="Hindi">Hindi</option>
                    <option value="Marathi">Marathi</option>
                  </select>
                </div>
              </div>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Deck Tabs & Toolbar */}
      {flashcards.length > 0 && (
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => {
                setActiveDeck("ALL");
                setCurrentIndex(0);
                setIsFlipped(false);
              }}
              className={`inline-flex items-center gap-1.5 rounded-full px-3.5 py-1.5 text-xs font-semibold transition-colors ${
                activeDeck === "ALL"
                  ? "bg-primary-600 text-white"
                  : "bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-slate-200"
              }`}
            >
              <FolderOpen className="h-3.5 w-3.5" /> All Decks ({flashcards.length})
            </button>
            {decks.map((dk) => (
              <div
                key={dk.deck_name}
                className={`inline-flex items-center rounded-full text-xs font-semibold transition-colors ${
                  activeDeck === dk.deck_name
                    ? "bg-primary-600 text-white"
                    : "bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300"
                }`}
              >
                <button
                  type="button"
                  onClick={() => {
                    setActiveDeck(dk.deck_name);
                    setCurrentIndex(0);
                    setIsFlipped(false);
                  }}
                  className="px-3 py-1.5"
                >
                  {dk.deck_name} ({dk.due} due / {dk.total})
                </button>
                {activeDeck === dk.deck_name && (
                  <span className="flex items-center pr-2 gap-1">
                    <button
                      type="button"
                      aria-label={`Rename deck ${dk.deck_name}`}
                      onClick={() => {
                        setRenamingDeck(dk.deck_name);
                        setNewDeckNameModal(dk.deck_name);
                      }}
                      className="p-0.5 hover:text-amber-200"
                    >
                      <Edit3 className="h-3 w-3" />
                    </button>
                    <button
                      type="button"
                      aria-label={`Delete deck ${dk.deck_name}`}
                      onClick={() => setDeletingDeck(dk.deck_name)}
                      className="p-0.5 hover:text-rose-200"
                    >
                      <Trash2 className="h-3 w-3" />
                    </button>
                  </span>
                )}
              </div>
            ))}
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-2">
              <div className="relative">
                <Search className="h-3.5 w-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={cardSearch}
                  onChange={(e) => {
                    setCardSearch(e.target.value);
                    setCurrentIndex(0);
                  }}
                  placeholder="Filter cards..."
                  className="rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 pl-8 pr-3 py-1.5 text-xs text-slate-900 dark:text-white"
                />
              </div>
              <select
                value={sortOrder}
                onChange={(e) => setSortOrder(e.target.value)}
                aria-label="Sort flashcards"
                className="rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1.5 text-xs text-slate-900 dark:text-white"
              >
                <option value="created_date">Newest First</option>
                <option value="next_review_date">Due Soonest</option>
                <option value="last_reviewed">Recently Studied</option>
              </select>
              <Button size="sm" variant={isShuffled ? "primary" : "outline"} leftIcon={<Shuffle className="h-3.5 w-3.5" />} onClick={handleToggleShuffle}>
                {isShuffled ? "Shuffled" : "Shuffle"}
              </Button>
              <Button size="sm" variant="outline" leftIcon={<RotateCcw className="h-3.5 w-3.5" />} onClick={handleRestartDeck}>
                Restart
              </Button>
            </div>

            {/* Cross-Module Actions */}
            <div className="flex flex-wrap items-center gap-2">
              <Button
                size="sm"
                variant="outline"
                leftIcon={<MessageSquare className="h-3.5 w-3.5" />}
                onClick={() => {
                  const target = currentCard;
                  const prompt = target
                    ? `Explain this flashcard concept clearly: ${target.question}`
                    : `Help me revise ${activeDeck === "ALL" ? "my flashcards" : activeDeck}`;
                  navigate(`/chat?prompt=${encodeURIComponent(prompt)}${target?.document_id ? `&docId=${target.document_id}` : ""}`);
                }}
              >
                Ask AI Chat
              </Button>
              <Button
                size="sm"
                variant="outline"
                leftIcon={<HelpCircle className="h-3.5 w-3.5" />}
                onClick={() =>
                  navigate("/quiz", {
                    state: {
                      documentIds: currentCard?.document_id ? [currentCard.document_id] : [],
                      topic: currentCard?.topic || (activeDeck !== "ALL" ? activeDeck : ""),
                      subject: currentCard?.subject || "",
                    },
                  })
                }
              >
                Quiz This Deck
              </Button>
              <Button
                size="sm"
                variant="outline"
                leftIcon={<GraduationCap className="h-3.5 w-3.5" />}
                onClick={() =>
                  navigate("/ai-teacher", {
                    state: {
                      documentId: currentCard?.document_id || "",
                      topic: currentCard?.topic || (activeDeck !== "ALL" ? activeDeck : ""),
                    },
                  })
                }
              >
                Oral Practice
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Error banner */}
      {loadError && (
        <div className="rounded-xl border border-rose-300 bg-rose-50 dark:border-rose-900 dark:bg-rose-950/30 p-3 text-sm text-rose-700 dark:text-rose-300 flex items-center justify-between">
          <span>{loadError}</span>
          <Button size="sm" variant="outline" onClick={loadAllData}>
            Retry
          </Button>
        </div>
      )}

      {/* Main Content */}
      <AnimatePresence mode="wait">
        {isGenerating ? (
          <motion.div
            key="generating"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="flex flex-col items-center justify-center py-20"
          >
            <div className="h-14 w-14 animate-spin rounded-full border-4 border-slate-200 border-t-primary-500 dark:border-slate-700 mb-4" />
            <h3 className="text-lg font-medium text-slate-900 dark:text-white">Generating Smart Flashcards...</h3>
            <p className="text-slate-500 dark:text-slate-400 text-sm">
              Extracting high-yield concepts and checking for duplicates
            </p>
          </motion.div>
        ) : isLoading ? (
          <motion.div key="loading" initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="flex justify-center py-20">
            <div className="h-10 w-10 animate-spin rounded-full border-4 border-slate-200 border-t-primary-500" />
          </motion.div>
        ) : filteredCards.length > 0 ? (
          viewMode === "study" && currentCard ? (
            <motion.div key="study" initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-4">
              <div className="flex items-center justify-between text-sm text-slate-600 dark:text-slate-300">
                <span className="font-semibold">
                  Card {safeIndex + 1} of {filteredCards.length}
                </span>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    leftIcon={<ChevronLeft className="h-4 w-4" />}
                    disabled={filteredCards.length <= 1}
                    onClick={() => {
                      setIsFlipped(false);
                      setCurrentIndex((prev) => (prev > 0 ? prev - 1 : filteredCards.length - 1));
                    }}
                  >
                    Prev
                  </Button>
                  <Button
                    size="sm"
                    variant="outline"
                    rightIcon={<ChevronRight className="h-4 w-4" />}
                    disabled={filteredCards.length <= 1}
                    onClick={() => {
                      setIsFlipped(false);
                      setCurrentIndex((prev) => (prev + 1 < filteredCards.length ? prev + 1 : 0));
                    }}
                  >
                    Next
                  </Button>
                </div>
              </div>

              <FlashcardFlipView
                card={currentCard}
                isFlipped={isFlipped}
                onFlip={() => setIsFlipped((f) => !f)}
                onToggleBookmark={handleToggleBookmark}
                onEdit={openEditModal}
                onDelete={setDeletingCard}
                onRegenerate={handleRegenerateCard}
                onRate={handleRateCard}
                isRating={isRating}
                onOpenSource={(docId) => navigate(`/library?doc=${encodeURIComponent(docId)}`)}
              />
            </motion.div>
          ) : (
            <motion.div key="grid" initial={{ opacity: 0 }} animate={{ opacity: 1 }} className="space-y-4">
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
                {filteredCards.slice(0, visibleGridCount).map((card, idx) => (
                  <div
                    key={card.id || card._id || idx}
                    className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 flex flex-col justify-between gap-3 shadow-sm"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex flex-wrap gap-1.5">
                        <span className={`text-[11px] font-semibold px-2 py-0.5 rounded capitalize ${MASTERY_STYLES[card.mastery_state || "new"]}`}>
                          {card.mastery_state || "new"}
                        </span>
                        <span className={`text-[11px] font-semibold px-2 py-0.5 rounded ${DIFFICULTY_STYLES[String(card.difficulty || "medium").toLowerCase()] || DIFFICULTY_STYLES.medium}`}>
                          {card.difficulty || "Medium"}
                        </span>
                      </div>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => openEditModal(card)}
                          aria-label="Edit card"
                          className="p-1 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                        >
                          <Edit3 className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeletingCard(card)}
                          aria-label="Delete card"
                          className="p-1 text-slate-400 hover:text-rose-600"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => handleToggleBookmark(card, !card.is_bookmarked)}
                          aria-label="Bookmark card"
                          className={`p-1 ${card.is_bookmarked ? "text-primary-500" : "text-slate-400"}`}
                        >
                          <Bookmark className="h-3.5 w-3.5" fill={card.is_bookmarked ? "currentColor" : "none"} />
                        </button>
                      </div>
                    </div>
                    <div>
                      <h4 className="font-semibold text-sm text-slate-900 dark:text-slate-100 mb-1.5">
                        {card.question}
                      </h4>
                      <p className="text-xs text-slate-600 dark:text-slate-400 line-clamp-3">
                        {card.answer}
                      </p>
                    </div>
                    <div className="flex items-center justify-between text-[11px] text-slate-400 pt-2 border-t border-slate-100 dark:border-slate-800">
                      <span>{card.deck_name || "General Deck"}</span>
                      <button
                        type="button"
                        onClick={() => {
                          const realIdx = filteredCards.findIndex((c) => (c.id || c._id) === (card.id || card._id));
                          setCurrentIndex(realIdx >= 0 ? realIdx : 0);
                          setIsFlipped(false);
                          setViewMode("study");
                        }}
                        className="text-primary-600 dark:text-primary-400 font-medium hover:underline"
                      >
                        Study card
                      </button>
                    </div>
                  </div>
                ))}
              </div>
              {visibleGridCount < filteredCards.length && (
                <div className="flex justify-center pt-2">
                  <Button variant="outline" onClick={() => setVisibleGridCount((c) => c + 24)}>
                    Load More ({filteredCards.length - visibleGridCount} remaining)
                  </Button>
                </div>
              )}
            </motion.div>
          )
        ) : flashcards.length > 0 ? (
          <Card>
            <CardContent className="py-12 text-center space-y-3">
              <p className="text-sm text-slate-500 dark:text-slate-400">
                No cards match the current deck or filter ({statusFilter}).
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => {
                  setActiveDeck("ALL");
                  setStatusFilter("all");
                  setCardSearch("");
                }}
              >
                Show All Cards
              </Button>
            </CardContent>
          </Card>
        ) : (
          <motion.div key="empty" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
            <Card>
              <CardContent className="pt-6">
                <NoFlashcards onGenerate={() => handleGenerate()} />
              </CardContent>
            </Card>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Edit Card Modal */}
      {editingCard && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <form
            onSubmit={handleSaveEdit}
            className="w-full max-w-lg rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-6 space-y-4 shadow-xl"
          >
            <h3 className="text-lg font-bold text-slate-900 dark:text-white">Edit Flashcard</h3>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Question</label>
              <textarea
                required
                rows={3}
                value={editForm.question}
                onChange={(e) => setEditForm((f) => ({ ...f, question: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 p-2.5 text-sm text-slate-900 dark:text-white"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Answer</label>
              <textarea
                required
                rows={3}
                value={editForm.answer}
                onChange={(e) => setEditForm((f) => ({ ...f, answer: e.target.value }))}
                className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 p-2.5 text-sm text-slate-900 dark:text-white"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-500 mb-1">Deck Name</label>
                <input
                  type="text"
                  required
                  value={editForm.deck_name}
                  onChange={(e) => setEditForm((f) => ({ ...f, deck_name: e.target.value }))}
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-sm text-slate-900 dark:text-white"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-500 mb-1">Difficulty</label>
                <select
                  value={editForm.difficulty}
                  onChange={(e) => setEditForm((f) => ({ ...f, difficulty: e.target.value }))}
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-sm text-slate-900 dark:text-white"
                >
                  <option value="Easy">Easy</option>
                  <option value="Medium">Medium</option>
                  <option value="Hard">Hard</option>
                </select>
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <Button type="button" variant="outline" onClick={() => setEditingCard(null)}>
                Cancel
              </Button>
              <Button type="submit" variant="primary" leftIcon={<Check className="h-4 w-4" />}>
                Save Changes
              </Button>
            </div>
          </form>
        </div>
      )}

      {/* Rename Deck Modal */}
      {renamingDeck && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <form
            onSubmit={handleRenameDeckSubmit}
            className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-6 space-y-4 shadow-xl"
          >
            <h3 className="text-lg font-bold text-slate-900 dark:text-white">Rename Deck</h3>
            <input
              type="text"
              required
              value={newDeckNameModal}
              onChange={(e) => setNewDeckNameModal(e.target.value)}
              className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-sm text-slate-900 dark:text-white"
            />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setRenamingDeck(null)}>
                Cancel
              </Button>
              <Button type="submit" variant="primary">
                Rename
              </Button>
            </div>
          </form>
        </div>
      )}

      {/* Delete Card Confirmation */}
      {deletingCard && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-6 space-y-4 shadow-xl">
            <h3 className="text-lg font-bold text-slate-900 dark:text-white">Delete Flashcard?</h3>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              This will permanently remove &ldquo;{deletingCard.question}&rdquo;.
            </p>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setDeletingCard(null)}>
                Cancel
              </Button>
              <Button variant="primary" className="bg-rose-600 hover:bg-rose-700" onClick={handleConfirmDeleteCard}>
                Delete
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Delete Deck Confirmation */}
      {deletingDeck && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-6 space-y-4 shadow-xl">
            <h3 className="text-lg font-bold text-slate-900 dark:text-white">Delete Deck &ldquo;{deletingDeck}&rdquo;?</h3>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              All flashcards in this deck will be permanently removed.
            </p>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setDeletingDeck(null)}>
                Cancel
              </Button>
              <Button variant="primary" className="bg-rose-600 hover:bg-rose-700" onClick={handleDeleteDeckConfirm}>
                Delete Deck
              </Button>
            </div>
          </div>
        </div>
      )}
    </motion.div>
  );
};

export default FlashcardsPage;
