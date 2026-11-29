import React, { useState, useEffect, useRef, useCallback } from "react";
import { Sparkles, FileText, Download, Copy, Check, ChevronDown } from "lucide-react";
import { toast } from "sonner";
import { motion, AnimatePresence } from "framer-motion";
import { useCopyToClipboard } from "@/hooks";
import { documentService, aiService } from "@/services";
import { useSympraVoice } from "@/contexts/SympraVoiceContext";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

const NOTE_TYPES = [
  { id: "short", label: "Short Notes", desc: "Brief bullet points for quick revision" },
  { id: "detailed", label: "Detailed Notes", desc: "Comprehensive notes with explanations" },
  { id: "summary", label: "Chapter Summary", desc: "A high-level overview of the entire document" },
  { id: "formula", label: "Formula & Key Points", desc: "Extracted formulas and key definitions only" },
];

export const NotesPage = () => {
  const [documents, setDocuments] = useState([]);
  const [generationMode, setGenerationMode] = useState("document");
  const [topicInput, setTopicInput] = useState("");
  const [selectedDoc, setSelectedDoc] = useState("");
  const [selectedType, setSelectedType] = useState("detailed");
  const [isGenerating, setIsGenerating] = useState(false);
  const [generatedNote, setGeneratedNote] = useState("");
  const [isDocumentsLoaded, setIsDocumentsLoaded] = useState(false);
  const { currentTask, completeTask, speak } = useSympraVoice();
  const taskHandledRef = useRef(null);
  const { copy, copied } = useCopyToClipboard();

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
    return () => {
      active = false;
    };
  }, []);

  const handleGenerate = useCallback(
    async (overrideDocId = null, overrideTopic = null, overrideMode = null) => {
      const mode = overrideMode || generationMode;
      const activeDoc = overrideDocId !== null ? overrideDocId : selectedDoc;
      const activeTopic = overrideTopic !== null ? overrideTopic : topicInput;

      if (mode === "document" && !activeDoc) {
        toast.error("Please select a document first");
        if (currentTask && currentTask.intent === "GENERATE_NOTES") {
          speak("Please select a document first");
          completeTask();
        }
        return;
      }
      if (mode === "topic" && !activeTopic.trim()) {
        toast.error("Please enter a topic first");
        if (currentTask && currentTask.intent === "GENERATE_NOTES") {
          speak("Please enter a topic first");
          completeTask();
        }
        return;
      }

      setIsGenerating(true);
      setGeneratedNote("");

      try {
        const payload = {
          document_id: mode === "document" ? activeDoc : null,
          topic: mode === "topic" ? activeTopic.trim() : null,
          note_type:
            NOTE_TYPES.find((t) => t.id === selectedType)?.label ||
            "Summary Notes",
        };
        const response = await aiService.generateNotes(payload);
        const notesContent = response?.data?.notes || response?.notes;
        if (notesContent) {
          setGeneratedNote(notesContent);
          toast.success("Notes generated successfully!");
          if (currentTask && currentTask.intent === "GENERATE_NOTES") {
            speak("Your notes are ready.");
          }
        } else {
          throw new Error("No notes content returned from API.");
        }
      } catch (err) {
        toast.error(err?.message || "Failed to generate study notes");
      } finally {
        setIsGenerating(false);
        if (currentTask && currentTask.intent === "GENERATE_NOTES") {
          completeTask();
        }
      }
    },
    [generationMode, selectedDoc, topicInput, selectedType, currentTask, completeTask, speak],
  );

  useEffect(() => {
    if (
      currentTask &&
      currentTask.intent === "GENERATE_NOTES" &&
      isDocumentsLoaded
    ) {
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
      } else if (
        source === "document" ||
        source === "selected_document" ||
        !source
      ) {
        setGenerationMode("document");
        let docToUse = selectedDoc;
        if (!docToUse && documents.length > 0) {
          docToUse = documents[0].id || documents[0]._id;
          setSelectedDoc(docToUse);
        }
        const timer = setTimeout(() => {
          handleGenerate(docToUse, null, "document");
        }, 400);
        return () => clearTimeout(timer);
      }
    }
  }, [currentTask, documents, selectedDoc, isDocumentsLoaded, handleGenerate]);

  const handleCopy = () => {
    if (!generatedNote) return;
    copy(generatedNote);
    toast.success("Notes copied to clipboard");
  };

  const handleDownload = () => {
    if (generatedNote) {
      const blob = new Blob([generatedNote], { type: "text/markdown" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "Study_Notes.md";
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      toast.success("Notes downloaded as Markdown");
    }
  };

  return (
    <div className="flex h-full flex-col overflow-hidden bg-slate-50 dark:bg-slate-900">
      <div className="flex h-16 shrink-0 items-center justify-between border-b border-slate-200 bg-white px-6 dark:border-slate-800 dark:bg-slate-900/50">
        <div>
          <h1 className="text-xl font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-2">
            <Sparkles className="h-5 w-5 text-primary-500" />
            AI Notes Generator
          </h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">
            Generate structured study notes from your uploaded materials
          </p>
        </div>
      </div>

      <div className="flex flex-col md:flex-row flex-1 overflow-y-auto md:overflow-hidden">
        <div className="w-full md:w-80 border-b md:border-b-0 md:border-r border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900 overflow-y-auto shrink-0 flex flex-col gap-6">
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

          <div className="space-y-3">
            <label className="text-sm font-medium text-slate-700 dark:text-slate-300">
              {generationMode === "document"
                ? "Select Study Material"
                : "Enter Topic"}
            </label>
            {generationMode === "document" ? (
              <div className="relative">
                <select
                  className="w-full appearance-none rounded-xl border border-slate-300 bg-white px-4 py-3 pr-10 text-sm text-slate-900 outline-none focus:border-primary-500 focus:ring-1 focus:ring-primary-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white"
                  value={selectedDoc}
                  onChange={(e) => setSelectedDoc(e.target.value)}
                >
                  <option value="" disabled>
                    Choose a document...
                  </option>
                  {documents.map((doc) => (
                    <option key={doc._id || doc.id} value={doc._id || doc.id}>
                      {doc.original_name ||
                        doc.file_name ||
                        doc.filename ||
                        doc.name}
                    </option>
                  ))}
                </select>
                <ChevronDown className="absolute right-3 top-1/2 h-5 w-5 -translate-y-1/2 text-slate-400 pointer-events-none" />
              </div>
            ) : (
              <input
                type="text"
                placeholder="e.g. Newton's Laws of Motion"
                value={topicInput}
                onChange={(e) => setTopicInput(e.target.value)}
                className="w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm text-slate-900 outline-none focus:border-primary-500 focus:ring-1 focus:ring-primary-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white placeholder-slate-400"
              />
            )}
          </div>

          <div className="space-y-3">
            <label className="text-sm font-medium text-slate-700 dark:text-slate-300">
              Note Type
            </label>
            <div className="flex flex-col gap-3">
              {NOTE_TYPES.map((type) => (
                <button
                  key={type.id}
                  type="button"
                  onClick={() => setSelectedType(type.id)}
                  className={`flex flex-col items-start rounded-xl border p-3 transition-all ${
                    selectedType === type.id
                      ? "border-primary-500 bg-primary-50 dark:bg-primary-900/20 dark:border-primary-500"
                      : "border-slate-200 bg-white hover:border-slate-300 dark:border-slate-700 dark:bg-slate-800 dark:hover:border-slate-600"
                  }`}
                >
                  <span
                    className={`text-sm font-semibold ${selectedType === type.id ? "text-primary-700 dark:text-primary-400" : "text-slate-900 dark:text-slate-100"}`}
                  >
                    {type.label}
                  </span>
                  <span className="text-xs text-slate-500 dark:text-slate-400 mt-1 text-left">
                    {type.desc}
                  </span>
                </button>
              ))}
            </div>
          </div>

          <div className="pt-4">
            <button
              type="button"
              onClick={() => handleGenerate()}
              disabled={isGenerating}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-primary-600 py-3 px-4 text-sm font-semibold text-white transition-colors hover:bg-primary-700 focus:outline-none focus:ring-2 focus:ring-primary-500 focus:ring-offset-2 disabled:opacity-70 disabled:cursor-not-allowed"
            >
              {isGenerating ? (
                <>
                  <div className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
                  Generating...
                </>
              ) : (
                <>
                  <Sparkles className="h-4 w-4" />
                  Generate Notes
                </>
              )}
            </button>
          </div>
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
                  Analyzing Document...
                </h3>
                <p className="text-slate-500 dark:text-slate-400 text-sm">
                  Extracting key concepts and preparing structured notes
                </p>
              </motion.div>
            ) : generatedNote ? (
              <motion.div
                key="result"
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                className="flex flex-col h-full bg-white dark:bg-slate-800 rounded-2xl shadow-sm border border-slate-200 dark:border-slate-700 overflow-hidden"
              >
                <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-700 px-6 py-4 bg-slate-50 dark:bg-slate-800/80">
                  <h3 className="font-medium text-slate-900 dark:text-white flex items-center gap-2">
                    <FileText className="h-4 w-4 text-primary-500" />
                    Generated Notes
                  </h3>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={handleCopy}
                      className="flex items-center gap-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 px-3 py-1.5 text-sm font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors"
                    >
                      {copied ? (
                        <Check className="h-4 w-4 text-green-500" />
                      ) : (
                        <Copy className="h-4 w-4" />
                      )}
                      Copy
                    </button>
                    <button
                      type="button"
                      onClick={handleDownload}
                      className="flex items-center gap-2 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 px-3 py-1.5 text-sm font-medium text-slate-700 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-800 transition-colors"
                    >
                      <Download className="h-4 w-4" />
                      Download MD
                    </button>
                  </div>
                </div>

                <div className="flex-1 overflow-y-auto p-8">
                  <div className="prose prose-slate dark:prose-invert max-w-none">
                    <ReactMarkdown remarkPlugins={[remarkGfm]}>
                      {generatedNote}
                    </ReactMarkdown>
                  </div>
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
                <p className="text-slate-500 dark:text-slate-400">
                  Select a study material from the left panel and choose the
                  type of notes you want to generate. Our AI will automatically
                  extract and organize the information for you.
                </p>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>
    </div>
  );
};

export default NotesPage;
