import React, { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { useNavigate } from "react-router-dom";
import {
  Sparkles,
  FileText,
  Download,
  Copy,
  Check,
  ChevronDown,
  Save,
  Pencil,
  Trash2,
  FolderOpen,
  Search,
  Brain,
  HelpCircle,
  Layers,
  Calendar,
  MessageSquare,
  X,
} from "lucide-react";
import { toast } from "sonner";
import { motion, AnimatePresence } from "framer-motion";
import { useCopyToClipboard } from "@/hooks";
import { documentService, aiService, noteService, subjectService } from "@/services";
import { useSympraVoice } from "@/contexts/SympraVoiceContext";
import { useApp } from "@/contexts/AppContext";
import { ROUTES } from "@/constants";
import { generateId } from "@/utils/format";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

const NOTE_TYPES = [
  { id: "short", label: "Short Notes", desc: "Brief bullet points for quick revision" },
  { id: "detailed", label: "Detailed Notes", desc: "Comprehensive notes with explanations" },
  { id: "summary", label: "Chapter Summary", desc: "A high-level overview of the entire document" },
  { id: "formula", label: "Formula & Key Points", desc: "Extracted formulas and key definitions only" },
];

const ACADEMIC_LEVELS = ["School", "Undergraduate", "Postgraduate", "Competitive Exam"];
const LANGUAGES = ["English", "Hindi", "Marathi"];

export const NotesPage = () => {
  const navigate = useNavigate();
  const { appSettings, invalidateScope } = useApp();

  const [documents, setDocuments] = useState([]);
  const [subjects, setSubjects] = useState([]);
  const [savedNotes, setSavedNotes] = useState([]);
  const [notesTotal, setNotesTotal] = useState(0);
  const [notesLimit, setNotesLimit] = useState(20);
  const [noteSearch, setNoteSearch] = useState("");
  const [activeTab, setActiveTab] = useState("generator");

  const [generationMode, setGenerationMode] = useState("document");
  const [topicInput, setTopicInput] = useState("");
  const [selectedDoc, setSelectedDoc] = useState("");
  const [selectedType, setSelectedType] = useState("detailed");
  const [selectedSubject, setSelectedSubject] = useState("General");
  const [chapterInput, setChapterInput] = useState("");
  const [academicLevel, setAcademicLevel] = useState("Undergraduate");
  const [language, setLanguage] = useState(() => appSettings?.language || "English");

  const [isGenerating, setIsGenerating] = useState(false);
  const [genStage, setGenStage] = useState("Analyzing study source...");
  const [activeNote, setActiveNote] = useState(null);
  const [generatedNote, setGeneratedNote] = useState("");
  const [isEditing, setIsEditing] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [editContent, setEditContent] = useState("");
  const [isSaving, setIsSaving] = useState(false);
  const [confirmDeleteNote, setConfirmDeleteNote] = useState(null);
  const [isDocumentsLoaded, setIsDocumentsLoaded] = useState(false);

  const { currentTask, completeTask, speak } = useSympraVoice();
  const taskHandledRef = useRef(null);
  const { copy, copied } = useCopyToClipboard();

  useEffect(() => {
    if (appSettings?.language) setLanguage(appSettings.language);
  }, [appSettings?.language]);

  const loadSavedNotes = useCallback(async (q = "", limitVal = notesLimit) => {
    try {
      const res = await noteService.list({ q: q || undefined, limit: limitVal });
      const payload = res?.data || res || {};
      const items = Array.isArray(payload.items) ? payload.items : Array.isArray(payload) ? payload : [];
      setSavedNotes(items);
      setNotesTotal(Number(payload.total ?? items.length));
    } catch {
      // non-fatal on initial load
    }
  }, [notesLimit]);

  useEffect(() => {
    let active = true;
    documentService
      .list()
      .then((res) => {
        if (!active) return;
        const list = Array.isArray(res?.data) ? res.data : Array.isArray(res) ? res : [];
        setDocuments(
          list.map((d) => ({
            ...d,
            name: d.original_name || d.file_name || d.name,
            id: d.id || d._id,
          })),
        );
        setIsDocumentsLoaded(true);
      })
      .catch(() => {
        if (!active) return;
        toast.error("Failed to load documents");
        setIsDocumentsLoaded(true);
      });

    subjectService
      .list()
      .then((res) => {
        if (!active) return;
        const subs = Array.isArray(res?.data) ? res.data : [];
        setSubjects(subs);
      })
      .catch(() => {});

    loadSavedNotes("", 20);
    return () => {
      active = false;
    };
  }, [loadSavedNotes]);

  const completedDocuments = useMemo(
    () =>
      documents.filter((d) => {
        const st = String(d.processing_status || d.status || "").toLowerCase();
        return !st || st === "completed" || st === "ready";
      }),
    [documents],
  );

  const handleGenerate = useCallback(
    async (overrideDocId = null, overrideTopic = null, overrideMode = null) => {
      const mode = overrideMode || generationMode;
      const activeDoc = overrideDocId !== null ? overrideDocId : selectedDoc;
      const activeTopic = (overrideTopic !== null ? overrideTopic : topicInput).trim();

      if (mode === "document" && !activeDoc) {
        toast.error("Please select a completed document first");
        if (currentTask && currentTask.intent === "GENERATE_NOTES") {
          speak("Please select a document first");
          completeTask();
        }
        return;
      }
      if (mode === "topic") {
        if (activeTopic.length < 2) {
          toast.error("Topic must be at least 2 characters");
          if (currentTask && currentTask.intent === "GENERATE_NOTES") {
            speak("Please enter a valid topic");
            completeTask();
          }
          return;
        }
        if (activeTopic.length > 300) {
          toast.error("Topic cannot exceed 300 characters");
          return;
        }
      }

      setIsGenerating(true);
      setIsEditing(false);
      setGenStage(mode === "document" ? "Retrieving indexed document chunks..." : "Researching topic structure...");

      try {
        const typeLabel = NOTE_TYPES.find((t) => t.id === selectedType)?.label || "Detailed Notes";
        const payload = {
          document_id: mode === "document" ? activeDoc : null,
          topic: mode === "topic" ? activeTopic : null,
          note_type: typeLabel,
          subject: selectedSubject || "General",
          chapter: chapterInput.trim() || null,
          academic_level: academicLevel,
          language,
          save: true,
          idempotency_key: `note-${Date.now()}-${generateId()}`,
        };
        setTimeout(() => setGenStage("Formatting structured Markdown notes & saving..."), 800);
        const response = await aiService.generateNotes(payload);
        const notesContent = response?.data?.notes || response?.notes;
        const savedObj = response?.data?.note || null;

        if (notesContent) {
          setGeneratedNote(notesContent);
          setActiveNote(savedObj);
          setEditTitle(savedObj?.title || (activeTopic ? `${activeTopic} (${typeLabel})` : "Study Notes"));
          setEditContent(notesContent);
          if (savedObj) {
            setSavedNotes((prev) => [savedObj, ...prev.filter((n) => (n.id || n._id) !== (savedObj.id || savedObj._id))]);
            setNotesTotal((t) => t + 1);
            invalidateScope?.("notes");
            invalidateScope?.("analytics");
          }
          toast.success("Notes generated and saved to your Library!");
          if (currentTask && currentTask.intent === "GENERATE_NOTES") {
            speak("Your notes are ready.");
          }
        } else {
          throw new Error("No notes content returned from API.");
        }
      } catch (err) {
        const msg = err?.response?.data?.detail || err?.message || "Failed to generate study notes";
        toast.error(msg);
      } finally {
        setIsGenerating(false);
        if (currentTask && currentTask.intent === "GENERATE_NOTES") {
          completeTask();
        }
      }
    },
    [
      generationMode,
      selectedDoc,
      topicInput,
      selectedType,
      selectedSubject,
      chapterInput,
      academicLevel,
      language,
      currentTask,
      completeTask,
      speak,
      invalidateScope,
    ],
  );

  useEffect(() => {
    if (currentTask && currentTask.intent === "GENERATE_NOTES" && isDocumentsLoaded) {
      if (taskHandledRef.current === currentTask.timestamp) return;
      taskHandledRef.current = currentTask.timestamp;

      const { source, topic_name } = currentTask.parameters || {};
      if (source === "topic" && topic_name) {
        setGenerationMode("topic");
        setTopicInput(topic_name);
        const timer = setTimeout(() => {
          handleGenerate(null, topic_name, "topic");
        }, 400);
        return () => clearTimeout(timer);
      } else {
        setGenerationMode("document");
        let docToUse = selectedDoc;
        if (!docToUse && completedDocuments.length > 0) {
          docToUse = completedDocuments[0].id || completedDocuments[0]._id;
          setSelectedDoc(docToUse);
        }
        const timer = setTimeout(() => {
          handleGenerate(docToUse, null, "document");
        }, 400);
        return () => clearTimeout(timer);
      }
    }
  }, [currentTask, completedDocuments, selectedDoc, isDocumentsLoaded, handleGenerate]);

  const handleOpenSavedNote = (note) => {
    setActiveNote(note);
    setGeneratedNote(note.content || "");
    setEditTitle(note.title || "Study Notes");
    setEditContent(note.content || "");
    setIsEditing(false);
  };

  const handleSaveEdit = async () => {
    if (!editTitle.trim() || !editContent.trim()) {
      toast.error("Title and note content cannot be empty");
      return;
    }
    setIsSaving(true);
    try {
      const noteId = activeNote?.id || activeNote?._id;
      if (noteId) {
        const res = await noteService.update(noteId, {
          title: editTitle.trim(),
          content: editContent,
          expected_version: activeNote?.version,
        });
        const updated = res?.data || res;
        setActiveNote(updated);
        setGeneratedNote(updated.content || editContent);
        setSavedNotes((prev) => prev.map((n) => ((n.id || n._id) === noteId ? updated : n)));
        toast.success("Note changes saved");
      } else {
        const res = await noteService.create({
          title: editTitle.trim(),
          content: editContent,
          document_id: generationMode === "document" ? selectedDoc || null : null,
          topic: generationMode === "topic" ? topicInput.trim() || null : null,
          subject: selectedSubject,
          chapter: chapterInput.trim() || null,
          academic_level: academicLevel,
          language,
          note_type: NOTE_TYPES.find((t) => t.id === selectedType)?.label || "Detailed Notes",
        });
        const created = res?.data || res;
        setActiveNote(created);
        setGeneratedNote(created.content || editContent);
        setSavedNotes((prev) => [created, ...prev]);
        setNotesTotal((t) => t + 1);
        invalidateScope?.("notes");
        invalidateScope?.("analytics");
        toast.success("Note saved to Library");
      }
      setIsEditing(false);
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Failed to save note");
    } finally {
      setIsSaving(false);
    }
  };

  const handleDeleteConfirmed = async () => {
    if (!confirmDeleteNote) return;
    const id = confirmDeleteNote.id || confirmDeleteNote._id;
    setConfirmDeleteNote(null);
    try {
      await noteService.remove(id);
      setSavedNotes((prev) => prev.filter((n) => (n.id || n._id) !== id));
      setNotesTotal((t) => Math.max(0, t - 1));
      if ((activeNote?.id || activeNote?._id) === id) {
        setActiveNote(null);
        setGeneratedNote("");
        setIsEditing(false);
      }
      invalidateScope?.("notes");
      invalidateScope?.("analytics");
      toast.success("Note deleted");
    } catch {
      toast.error("Failed to delete note");
    }
  };

  const handleCopy = () => {
    if (!generatedNote) return;
    copy(generatedNote);
    toast.success("Notes copied to clipboard");
  };

  const triggerDownloadBlob = (blob, filename) => {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  const handleDownload = async (format = "md") => {
    if (!generatedNote) return;
    const noteId = activeNote?.id || activeNote?._id;
    const safeTitle = (activeNote?.title || editTitle || "Study_Notes").replace(/[^a-z0-9_-]+/gi, "_");
    if (noteId) {
      try {
        const blob = await noteService.exportFile(noteId, format);
        triggerDownloadBlob(blob, `${safeTitle}.${format}`);
        toast.success(`Downloaded ${format.toUpperCase()}`);
        return;
      } catch {
        // fall through to local MD export if format === 'md'
      }
    }
    if (format === "md") {
      triggerDownloadBlob(new Blob([generatedNote], { type: "text/markdown" }), `${safeTitle}.md`);
      toast.success("Notes downloaded as Markdown");
    } else {
      toast.error("Save the note first to download PDF");
    }
  };

  const activeNoteId = activeNote?.id || activeNote?._id || null;

  return (
    <div className="flex h-full flex-col overflow-hidden bg-slate-50 dark:bg-slate-900">
      <div className="flex h-16 shrink-0 items-center justify-between border-b border-slate-200 bg-white px-6 dark:border-slate-800 dark:bg-slate-900/50">
        <div>
          <h1 className="text-xl font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-2">
            <Sparkles className="h-5 w-5 text-primary-500" />
            AI Notes Generator
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Generate, edit, save, and export structured study notes from your materials
          </p>
        </div>
        <div className="flex items-center gap-2 bg-slate-100 dark:bg-slate-800 p-1 rounded-xl">
          <button
            type="button"
            onClick={() => setActiveTab("generator")}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium transition ${activeTab === "generator" ? "bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm" : "text-slate-500"}`}
          >
            Generator
          </button>
          <button
            type="button"
            onClick={() => {
              setActiveTab("saved");
              loadSavedNotes(noteSearch, notesLimit);
            }}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium transition flex items-center gap-1.5 ${activeTab === "saved" ? "bg-white dark:bg-slate-700 text-slate-900 dark:text-white shadow-sm" : "text-slate-500"}`}
          >
            <FolderOpen className="h-3.5 w-3.5" />
            Saved Notes ({notesTotal})
          </button>
        </div>
      </div>

      <div className="flex flex-col md:flex-row flex-1 overflow-y-auto md:overflow-hidden">
        <div className="w-full md:w-80 border-b md:border-b-0 md:border-r border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900 overflow-y-auto shrink-0 flex flex-col gap-4">
          {activeTab === "saved" ? (
            <div className="flex flex-col gap-3">
              <div className="relative">
                <Search className="h-4 w-4 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  value={noteSearch}
                  onChange={(e) => {
                    setNoteSearch(e.target.value);
                    loadSavedNotes(e.target.value, notesLimit);
                  }}
                  placeholder="Search saved notes..."
                  className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 pl-9 pr-3 py-2 text-xs text-slate-900 dark:text-white outline-none"
                />
              </div>
              {savedNotes.length === 0 ? (
                <p className="text-xs text-slate-500 text-center py-6">
                  No saved notes found. Generate a note to save it here.
                </p>
              ) : (
                <div className="space-y-2">
                  {savedNotes.map((n) => {
                    const nid = n.id || n._id;
                    const isSelected = activeNoteId === nid;
                    return (
                      <div
                        key={nid}
                        className={`rounded-xl border p-3 transition cursor-pointer ${isSelected ? "border-primary-500 bg-primary-50/70 dark:bg-primary-950/30" : "border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800"}`}
                        onClick={() => handleOpenSavedNote(n)}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <p className="text-xs font-semibold text-slate-900 dark:text-slate-100 line-clamp-2">
                            {n.title}
                          </p>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setConfirmDeleteNote(n);
                            }}
                            className="p-1 rounded text-slate-400 hover:text-rose-500"
                            aria-label="Delete note"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                        <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                          {n.subject || "General"} • {n.note_type} • {n.language}
                        </p>
                      </div>
                    );
                  })}
                  {savedNotes.length < notesTotal && (
                    <button
                      type="button"
                      onClick={() => {
                        const nextLim = notesLimit + 20;
                        setNotesLimit(nextLim);
                        loadSavedNotes(noteSearch, nextLim);
                      }}
                      className="w-full py-2 text-xs font-medium text-primary-600 dark:text-primary-400 hover:underline"
                    >
                      Load more notes ({notesTotal - savedNotes.length} remaining)
                    </button>
                  )}
                </div>
              )}
            </div>
          ) : (
            <>
              <div className="flex bg-slate-100 dark:bg-slate-800 p-1 rounded-xl">
                <button
                  type="button"
                  onClick={() => setGenerationMode("document")}
                  className={`flex-1 text-sm font-medium py-1.5 rounded-lg transition-colors ${generationMode === "document" ? "bg-white dark:bg-slate-700 shadow-sm text-slate-900 dark:text-white" : "text-slate-500 dark:text-slate-400 hover:text-slate-700 dark:hover:text-slate-300"}`}
                >
                  From Document
                </button>
                <button
                  type="button"
                  onClick={() => setGenerationMode("topic")}
                  className={`flex-1 text-sm font-medium py-1.5 rounded-lg transition-colors ${generationMode === "topic" ? "bg-white dark:bg-slate-700 shadow-sm text-slate-900 dark:text-white" : "text-slate-500 dark:text-slate-400 hover:text-slate-700 dark:hover:text-slate-300"}`}
                >
                  From Topic
                </button>
              </div>

              <div className="space-y-2">
                <label className="text-xs font-medium text-slate-700 dark:text-slate-300">
                  {generationMode === "document" ? "Select Completed Study Material" : "Enter Topic (2-300 chars)"}
                </label>
                {generationMode === "document" ? (
                  <>
                    <div className="relative">
                      <select
                        className="w-full appearance-none rounded-xl border border-slate-300 bg-white px-3 py-2.5 pr-9 text-sm text-slate-900 outline-none focus:border-primary-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                        value={selectedDoc}
                        onChange={(e) => setSelectedDoc(e.target.value)}
                      >
                        <option value="" disabled>
                          {completedDocuments.length === 0 ? "No ready documents available" : "Choose a document..."}
                        </option>
                        {completedDocuments.map((doc) => (
                          <option key={doc._id || doc.id} value={doc._id || doc.id}>
                            {doc.original_name || doc.file_name || doc.filename || doc.name}
                          </option>
                        ))}
                      </select>
                      <ChevronDown className="absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400 pointer-events-none" />
                    </div>
                    {documents.length > completedDocuments.length && (
                      <p className="text-[11px] text-amber-600 dark:text-amber-400">
                        {documents.length - completedDocuments.length} pending/processing doc(s) hidden until ready.
                      </p>
                    )}
                  </>
                ) : (
                  <input
                    type="text"
                    maxLength={300}
                    placeholder="e.g. Newton's Laws of Motion"
                    value={topicInput}
                    onChange={(e) => setTopicInput(e.target.value)}
                    className="w-full rounded-xl border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-primary-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white placeholder-slate-400"
                  />
                )}
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="text-[11px] font-medium text-slate-600 dark:text-slate-400">Subject</label>
                  <select
                    value={selectedSubject}
                    onChange={(e) => setSelectedSubject(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1.5 text-xs text-slate-900 dark:text-white"
                  >
                    <option value="General">General</option>
                    {subjects.map((s) => (
                      <option key={s.id || s._id || s.subject_name} value={s.subject_name}>
                        {s.subject_name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="text-[11px] font-medium text-slate-600 dark:text-slate-400">Level</label>
                  <select
                    value={academicLevel}
                    onChange={(e) => setAcademicLevel(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1.5 text-xs text-slate-900 dark:text-white"
                  >
                    {ACADEMIC_LEVELS.map((lvl) => (
                      <option key={lvl} value={lvl}>{lvl}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="text-[11px] font-medium text-slate-600 dark:text-slate-400">Chapter (Optional)</label>
                  <input
                    type="text"
                    maxLength={120}
                    placeholder="e.g. Ch 3"
                    value={chapterInput}
                    onChange={(e) => setChapterInput(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1.5 text-xs text-slate-900 dark:text-white"
                  />
                </div>
                <div>
                  <label className="text-[11px] font-medium text-slate-600 dark:text-slate-400">Language</label>
                  <select
                    value={language}
                    onChange={(e) => setLanguage(e.target.value)}
                    className="mt-1 w-full rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2.5 py-1.5 text-xs text-slate-900 dark:text-white"
                  >
                    {LANGUAGES.map((lang) => (
                      <option key={lang} value={lang}>{lang}</option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="space-y-2">
                <label className="text-xs font-medium text-slate-700 dark:text-slate-300">Note Type</label>
                <div className="flex flex-col gap-2">
                  {NOTE_TYPES.map((type) => (
                    <button
                      key={type.id}
                      type="button"
                      onClick={() => setSelectedType(type.id)}
                      className={`flex flex-col items-start rounded-xl border p-2.5 transition-all ${
                        selectedType === type.id
                          ? "border-primary-500 bg-primary-50 dark:bg-primary-900/20"
                          : "border-slate-200 bg-white hover:border-slate-300 dark:border-slate-700 dark:bg-slate-800"
                      }`}
                    >
                      <span className={`text-xs font-semibold ${selectedType === type.id ? "text-primary-700 dark:text-primary-400" : "text-slate-900 dark:text-slate-100"}`}>
                        {type.label}
                      </span>
                      <span className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5 text-left">
                        {type.desc}
                      </span>
                    </button>
                  ))}
                </div>
              </div>

              <button
                type="button"
                onClick={() => handleGenerate()}
                disabled={isGenerating}
                className="flex w-full items-center justify-center gap-2 rounded-xl bg-primary-600 py-3 px-4 text-sm font-semibold text-white transition-colors hover:bg-primary-700 disabled:opacity-70 disabled:cursor-not-allowed"
              >
                {isGenerating ? (
                  <>
                    <div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
                    Generating...
                  </>
                ) : (
                  <>
                    <Sparkles className="h-4 w-4" />
                    Generate &amp; Save Notes
                  </>
                )}
              </button>
            </>
          )}
        </div>

        <div className="flex-1 overflow-hidden bg-slate-50 dark:bg-slate-900 flex flex-col relative p-6">
          <AnimatePresence mode="wait">
            {isGenerating ? (
              <motion.div
                key="generating"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="flex-1 flex flex-col items-center justify-center"
              >
                <div className="h-16 w-16 animate-spin rounded-full border-4 border-slate-200 border-t-primary-500 dark:border-slate-700 dark:border-t-primary-500 mb-6" />
                <h3 className="text-lg font-medium text-slate-900 dark:text-white mb-2">
                  Preparing Study Notes...
                </h3>
                <p className="text-slate-500 dark:text-slate-400 text-sm">{genStage}</p>
              </motion.div>
            ) : generatedNote ? (
              <motion.div
                key="result"
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                className="flex flex-col h-full bg-white dark:bg-slate-800 rounded-2xl shadow-sm border border-slate-200 dark:border-slate-700 overflow-hidden"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-700 px-5 py-3 bg-slate-50 dark:bg-slate-800/80">
                  <div className="min-w-0">
                    <h3 className="font-medium text-slate-900 dark:text-white flex items-center gap-2 truncate">
                      <FileText className="h-4 w-4 text-primary-500 shrink-0" />
                      <span className="truncate">{activeNote?.title || editTitle || "Generated Notes"}</span>
                    </h3>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400">
                      {activeNote?.subject || selectedSubject} • {activeNote?.language || language}
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-1.5">
                    {isEditing ? (
                      <>
                        <button
                          type="button"
                          onClick={handleSaveEdit}
                          disabled={isSaving}
                          className="flex items-center gap-1.5 rounded-lg bg-primary-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-primary-700"
                        >
                          <Save className="h-3.5 w-3.5" />
                          {isSaving ? "Saving..." : "Save"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setIsEditing(false)}
                          className="rounded-lg border border-slate-200 dark:border-slate-700 px-2.5 py-1.5 text-xs font-medium text-slate-600 dark:text-slate-300"
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        onClick={() => {
                          setEditTitle(activeNote?.title || editTitle || "Study Notes");
                          setEditContent(generatedNote);
                          setIsEditing(true);
                        }}
                        className="flex items-center gap-1.5 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 px-2.5 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-50"
                      >
                        <Pencil className="h-3.5 w-3.5" />
                        Edit
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={handleCopy}
                      className="flex items-center gap-1.5 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 px-2.5 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-300"
                    >
                      {copied ? <Check className="h-3.5 w-3.5 text-green-500" /> : <Copy className="h-3.5 w-3.5" />}
                      Copy
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDownload("md")}
                      className="flex items-center gap-1.5 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 px-2.5 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-300"
                    >
                      <Download className="h-3.5 w-3.5" />
                      MD
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDownload("pdf")}
                      className="flex items-center gap-1.5 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 px-2.5 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-300"
                    >
                      <Download className="h-3.5 w-3.5" />
                      PDF
                    </button>
                    {activeNoteId && (
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteNote(activeNote)}
                        className="flex items-center gap-1 rounded-lg border border-rose-200 dark:border-rose-900/50 px-2.5 py-1.5 text-xs font-medium text-rose-600 dark:text-rose-400"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 border-b border-slate-100 dark:border-slate-700/70 px-5 py-2 bg-white dark:bg-slate-800/40 text-xs">
                  <span className="text-slate-400 font-medium">Use note in:</span>
                  <button
                    type="button"
                    onClick={() => navigate(ROUTES.chat, { state: { initialMessage: `Explain key points from my notes "${activeNote?.title || "Study Notes"}":\n${generatedNote.slice(0, 1200)}` } })}
                    className="inline-flex items-center gap-1 rounded-md px-2 py-1 bg-slate-100 dark:bg-slate-700/60 hover:bg-primary-50 dark:hover:bg-primary-950/40 text-slate-700 dark:text-slate-200"
                  >
                    <MessageSquare className="h-3 w-3" /> AI Chat
                  </button>
                  <button
                    type="button"
                    onClick={() => navigate(ROUTES.mindmap, { state: { noteId: activeNoteId, documentId: activeNote?.document_id || selectedDoc } })}
                    className="inline-flex items-center gap-1 rounded-md px-2 py-1 bg-slate-100 dark:bg-slate-700/60 hover:bg-primary-50 dark:hover:bg-primary-950/40 text-slate-700 dark:text-slate-200"
                  >
                    <Brain className="h-3 w-3" /> Mind Map
                  </button>
                  <button
                    type="button"
                    onClick={() => navigate(ROUTES.quiz, { state: { topic: activeNote?.topic || activeNote?.title, documentId: activeNote?.document_id || selectedDoc } })}
                    className="inline-flex items-center gap-1 rounded-md px-2 py-1 bg-slate-100 dark:bg-slate-700/60 hover:bg-primary-50 dark:hover:bg-primary-950/40 text-slate-700 dark:text-slate-200"
                  >
                    <HelpCircle className="h-3 w-3" /> Quiz
                  </button>
                  <button
                    type="button"
                    onClick={() => navigate(ROUTES.flashcards, { state: { noteId: activeNoteId, topic: activeNote?.topic || activeNote?.title, documentId: activeNote?.document_id || selectedDoc } })}
                    className="inline-flex items-center gap-1 rounded-md px-2 py-1 bg-slate-100 dark:bg-slate-700/60 hover:bg-primary-50 dark:hover:bg-primary-950/40 text-slate-700 dark:text-slate-200"
                  >
                    <Layers className="h-3 w-3" /> Flashcards
                  </button>
                  <button
                    type="button"
                    onClick={() => navigate(ROUTES.planner, { state: { revisionTitle: `Revise: ${activeNote?.title || "Notes"}` } })}
                    className="inline-flex items-center gap-1 rounded-md px-2 py-1 bg-slate-100 dark:bg-slate-700/60 hover:bg-primary-50 dark:hover:bg-primary-950/40 text-slate-700 dark:text-slate-200"
                  >
                    <Calendar className="h-3 w-3" /> Schedule Revision
                  </button>
                </div>

                <div className="flex-1 overflow-y-auto p-6">
                  {isEditing ? (
                    <div className="space-y-3 h-full flex flex-col">
                      <input
                        type="text"
                        value={editTitle}
                        onChange={(e) => setEditTitle(e.target.value)}
                        className="w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 px-4 py-2 text-sm font-semibold text-slate-900 dark:text-white outline-none"
                      />
                      <textarea
                        value={editContent}
                        onChange={(e) => setEditContent(e.target.value)}
                        className="flex-1 min-h-[300px] w-full rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-900 p-4 font-mono text-xs text-slate-900 dark:text-slate-100 outline-none"
                      />
                    </div>
                  ) : (
                    <div className="prose prose-slate dark:prose-invert max-w-none">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{generatedNote}</ReactMarkdown>
                    </div>
                  )}
                </div>
              </motion.div>
            ) : (
              <motion.div
                key="empty"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                className="flex-1 flex flex-col items-center justify-center text-center max-w-md mx-auto"
              >
                <div className="h-20 w-20 bg-primary-50 dark:bg-primary-900/20 text-primary-500 rounded-full flex items-center justify-center mb-6">
                  <FileText className="h-10 w-10" />
                </div>
                <h3 className="text-xl font-semibold text-slate-900 dark:text-white mb-2">
                  No Notes Generated Yet
                </h3>
                <p className="text-slate-500 dark:text-slate-400 text-sm">
                  Select a completed study material or enter a topic on the left. Notes are saved automatically to your Library.
                </p>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>

      <AnimatePresence>
        {confirmDeleteNote && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 backdrop-blur-sm p-4"
            onClick={() => setConfirmDeleteNote(null)}
          >
            <motion.div
              initial={{ scale: 0.96, y: 8 }}
              animate={{ scale: 1, y: 0 }}
              exit={{ scale: 0.96, y: 8 }}
              className="w-full max-w-sm rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-5 shadow-xl"
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">Delete saved note?</h3>
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                    &ldquo;{confirmDeleteNote.title}&rdquo; will be permanently removed from MongoDB.
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => setConfirmDeleteNote(null)}
                  className="text-slate-400 hover:text-slate-600"
                  aria-label="Cancel"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="mt-5 flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setConfirmDeleteNote(null)}
                  className="rounded-lg px-3.5 py-2 text-xs font-medium text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleDeleteConfirmed}
                  className="rounded-lg bg-rose-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-rose-700"
                >
                  Delete Note
                </button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
};

export default NotesPage;
