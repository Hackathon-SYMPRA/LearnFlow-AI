import React, { useState, useEffect, useRef, useCallback, useMemo } from "react";
import {
  GraduationCap,
  Mic,
  Sparkles,
  Square,
  Play,
  FileText,
  Send,
  Volume2,
  SkipForward,
  Award,
  FolderOpen,
  Trash2,
  MessageSquare,
  HelpCircle,
  Layers,
  Calendar,
  RotateCcw,
} from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";
import { toast } from "sonner";
import { documentService, mockTestService, noteService } from "@/services";
import { useParams, useNavigate, useLocation } from "react-router-dom";
import { useSympraVoice } from "@/contexts/SympraVoiceContext";
import { useApp } from "@/contexts/AppContext";
import { ROUTES } from "@/constants";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { generateId } from "@/utils/format";

const LANG_CODES = {
  English: "en-IN",
  Hindi: "hi-IN",
  Marathi: "mr-IN",
};

export const AITeacherPage = () => {
  const { sessionId } = useParams();
  const navigate = useNavigate();
  const location = useLocation();
  const { appSettings, invalidateScope } = useApp();
  const { currentTask, completeTask, setIsAssistantActive } = useSympraVoice();

  const [documents, setDocuments] = useState([]);
  const [savedNotes, setSavedNotes] = useState([]);
  const [pastTests, setPastTests] = useState([]);
  const [showHistory, setShowHistory] = useState(false);

  const [sourceMode, setSourceMode] = useState("document");
  const [selectedDoc, setSelectedDoc] = useState(() => location.state?.documentId || "");
  const [selectedNoteId, setSelectedNoteId] = useState("");
  const [language, setLanguage] = useState(() => appSettings?.language || "English");
  const [difficulty, setDifficulty] = useState("Medium");
  const [adaptiveDifficulty, setAdaptiveDifficulty] = useState(() => appSettings?.adaptive_difficulty !== false);
  const [maxQuestions, setMaxQuestions] = useState(5);

  const [activeExam, setActiveExam] = useState(null);
  const [helpMessages, setHelpMessages] = useState([]);
  const [isTyping, setIsTyping] = useState(false);
  const [isDocumentsLoaded, setIsDocumentsLoaded] = useState(false);

  // Typed + Voice transcript share this editable input (NO automatic voice submission!)
  const [textInput, setTextInput] = useState("");
  const [isRecording, setIsRecording] = useState(false);
  const [interimTranscript, setInterimTranscript] = useState("");
  const [voiceCaptured, setVoiceCaptured] = useState(false);

  const taskHandledRef = useRef(null);
  const recognitionRef = useRef(null);
  const isEvaluatingRef = useRef(false);

  useEffect(() => {
    if (appSettings?.language && !activeExam) setLanguage(appSettings.language);
  }, [appSettings?.language, activeExam]);

  const speakText = useCallback(
    (text, langOverride = null) => {
      if (appSettings?.ai_voice_responses === false) return;
      if (!("speechSynthesis" in window)) return;
      window.speechSynthesis.cancel();
      const cleanText = text ? text.replace(/[*_~`#]/g, "").trim() : "";
      if (!cleanText) return;
      const utterance = new SpeechSynthesisUtterance(cleanText);
      const effLang = langOverride || activeExam?.language || language || "English";
      const targetCode = LANG_CODES[effLang] || "en-IN";
      utterance.lang = targetCode;
      const spd = String(appSettings?.voice_speed || "Normal").toLowerCase();
      utterance.rate = spd === "slow" ? 0.85 : spd === "fast" ? 1.25 : 1.0;

      const voices = window.speechSynthesis.getVoices();
      if (voices.length > 0) {
        const match =
          voices.find((v) => v.lang.toLowerCase().startsWith(targetCode.slice(0, 2))) ||
          voices.find((v) => v.lang.includes(targetCode));
        if (match) {
          utterance.voice = match;
          utterance.lang = match.lang;
        }
      }
      window.speechSynthesis.speak(utterance);
    },
    [appSettings, activeExam?.language, language],
  );

  const loadPastTests = useCallback(async () => {
    try {
      const res = await mockTestService.list({ limit: 30 });
      const items = res?.data?.items || res?.data || [];
      setPastTests(Array.isArray(items) ? items : []);
      return items;
    } catch {
      return [];
    }
  }, []);

  useEffect(() => {
    let active = true;
    Promise.all([
      documentService.list().catch(() => ({ data: [] })),
      noteService.list({ limit: 40 }).catch(() => ({ data: { items: [] } })),
      loadPastTests(),
    ]).then(([docRes, noteRes, testsList]) => {
      if (!active) return;
      const docs = Array.isArray(docRes?.data) ? docRes.data : [];
      setDocuments(
        docs.map((d) => ({
          ...d,
          name: d.original_name || d.file_name || d.name,
          id: d.id || d._id,
        })),
      );
      setSavedNotes(Array.isArray(noteRes?.data?.items) ? noteRes.data.items : []);
      setIsDocumentsLoaded(true);

      // Resume URL session or latest active exam automatically across page reloads
      if (sessionId) {
        mockTestService
          .get(sessionId)
          .then((r) => {
            if (active && (r?.data || r)) setActiveExam(r.data || r);
          })
          .catch(() => {});
      } else if (Array.isArray(testsList)) {
        const resumable = testsList.find((t) => t.status === "Active" || t.status === "Interrupted");
        if (resumable) {
          setActiveExam(resumable);
        }
      }
    });
    return () => {
      active = false;
      if ("speechSynthesis" in window) window.speechSynthesis.cancel();
      try {
        recognitionRef.current?.stop();
      } catch {
        // ignore
      }
    };
  }, [sessionId, loadPastTests]);

  const completedDocuments = useMemo(
    () =>
      documents.filter((d) => {
        const st = String(d.processing_status || d.status || "").toLowerCase();
        return !st || st === "completed" || st === "ready";
      }),
    [documents],
  );

  const startMockTest = useCallback(
    async (overrideDocId = null) => {
      const mode = overrideDocId ? "document" : sourceMode;
      const docId = overrideDocId || selectedDoc;
      if (mode === "document" && !docId) {
        toast.error("Please select a completed study document first");
        return;
      }
      if (mode === "note" && !selectedNoteId) {
        toast.error("Please select a saved note first");
        return;
      }

      setIsTyping(true);
      setHelpMessages([]);
      setTextInput("");
      setVoiceCaptured(false);
      try {
        const res = await mockTestService.start({
          document_id: mode === "document" ? docId : null,
          note_id: mode === "note" ? selectedNoteId : null,
          language,
          difficulty,
          adaptive_difficulty: adaptiveDifficulty,
          max_questions: Number(maxQuestions) || 5,
        });
        const exam = res?.data || res;
        setActiveExam(exam);
        setPastTests((prev) => [exam, ...prev.filter((t) => (t.id || t._id) !== (exam.id || exam._id))]);
        navigate(`${ROUTES["ai-teacher"]}/${exam.id || exam._id}`, { replace: true });
        if (exam.current_question) speakText(exam.current_question, exam.language);
        toast.success("Oral mock test started!");
      } catch (err) {
        toast.error(err?.response?.data?.detail || err?.message || "Failed to start mock test");
      } finally {
        setIsTyping(false);
      }
    },
    [sourceMode, selectedDoc, selectedNoteId, language, difficulty, adaptiveDifficulty, maxQuestions, navigate, speakText],
  );

  useEffect(() => {
    if (currentTask && currentTask.intent === "AI_TEACHER_TEST" && isDocumentsLoaded) {
      if (taskHandledRef.current === currentTask.timestamp) return;
      taskHandledRef.current = currentTask.timestamp;
      let docToUse = selectedDoc;
      if (!docToUse && completedDocuments.length > 0) {
        docToUse = completedDocuments[0].id || completedDocuments[0]._id;
        setSelectedDoc(docToUse);
      }
      if (docToUse) {
        const timer = setTimeout(() => {
          startMockTest(docToUse);
          completeTask();
        }, 400);
        return () => clearTimeout(timer);
      }
      completeTask();
    }
  }, [currentTask, completedDocuments, selectedDoc, isDocumentsLoaded, startMockTest, completeTask]);

  const submitAnswer = async (answerText, helpMode = null) => {
    const examId = activeExam?.id || activeExam?._id;
    const trimmed = String(answerText || "").trim();
    if (!examId || !trimmed || isEvaluatingRef.current) return;

    isEvaluatingRef.current = true;
    setIsTyping(true);
    try {
      const res = await mockTestService.submitAnswer(examId, {
        user_answer: trimmed,
        idempotency_key: helpMode ? undefined : `ans-${examId}-${(activeExam.items || []).length}-${generateId()}`,
        help_mode: helpMode || undefined,
      });
      const data = res?.data || res;
      if (helpMode && data?.help_text) {
        setHelpMessages((prev) => [...prev, { id: generateId(), mode: helpMode, text: data.help_text }]);
        speakText(data.help_text, activeExam?.language);
      } else if (data?.session) {
        setActiveExam(data.session);
        setTextInput("");
        setVoiceCaptured(false);
        setHelpMessages([]);
        if (data.completed) {
          invalidateScope?.("mock_tests");
          invalidateScope?.("analytics");
          loadPastTests();
          speakText(
            `Examination complete. Your overall score is ${data.session.percentage} percent.`,
            data.session.language,
          );
          toast.success("Oral examination completed!");
        } else if (data.next_question) {
          const evalNote = data.evaluation ? `${data.evaluation.verdict}. Score ${data.evaluation.score} out of 10. ` : "";
          speakText(`${evalNote}Next question: ${data.next_question}`, data.session.language);
        }
      }
    } catch (err) {
      toast.error(err?.response?.data?.detail || "Failed to evaluate answer. Your draft is preserved.");
    } finally {
      isEvaluatingRef.current = false;
      setIsTyping(false);
    }
  };

  const handleSkipQuestion = async () => {
    const examId = activeExam?.id || activeExam?._id;
    if (!examId || isTyping) return;
    setIsTyping(true);
    try {
      const res = await mockTestService.nextQuestion(examId);
      const sess = res?.data?.session || res?.data;
      if (sess) {
        setActiveExam(sess);
        setHelpMessages([]);
        if (sess.status === "Completed") {
          invalidateScope?.("analytics");
          loadPastTests();
        } else if (sess.current_question) {
          speakText(sess.current_question, sess.language);
        }
      }
    } catch {
      toast.error("Failed to advance to next question");
    } finally {
      setIsTyping(false);
    }
  };

  const handleFinishEarly = async () => {
    const examId = activeExam?.id || activeExam?._id;
    if (!examId) return;
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    setIsTyping(true);
    try {
      const res = await mockTestService.finish(examId);
      const sess = res?.data || res;
      setActiveExam(sess);
      invalidateScope?.("mock_tests");
      invalidateScope?.("analytics");
      loadPastTests();
      toast.success("Test finished and scorecard saved!");
    } catch {
      toast.error("Failed to finish test");
    } finally {
      setIsTyping(false);
    }
  };

  const startRecording = useCallback(() => {
    if (appSettings?.voice_input === false) {
      toast.info("Voice input is disabled in Settings");
      return;
    }
    try {
      setIsAssistantActive?.(false);
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) {
        toast.error("Speech recognition is not supported in this browser. Type your answer below.");
        return;
      }
      const recognition = new SR();
      recognition.continuous = false;
      recognition.interimResults = true;
      recognition.lang = LANG_CODES[activeExam?.language || language] || "en-IN";

      recognition.onstart = () => {
        setIsRecording(true);
        if ("speechSynthesis" in window) window.speechSynthesis.cancel();
      };
      recognition.onresult = (event) => {
        let interimText = "";
        let finalText = "";
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const r = event.results[i];
          if (r.isFinal) finalText += r[0].transcript;
          else interimText += r[0].transcript;
        }
        setInterimTranscript(interimText);
        // Populate editable input instead of auto-submitting (M07-Q33/Q34/Q36/Q40)
        if (finalText.trim()) {
          setTextInput((prev) => (prev ? `${prev.trim()} ${finalText.trim()}` : finalText.trim()));
          setVoiceCaptured(true);
        }
      };
      recognition.onerror = (event) => {
        if (event.error !== "no-speech") {
          toast.error(`Microphone error: ${event.error}. Try typing your answer.`);
        }
        setIsRecording(false);
        setInterimTranscript("");
      };
      recognition.onend = () => {
        setIsRecording(false);
        setInterimTranscript("");
      };
      recognition.start();
      recognitionRef.current = recognition;
    } catch {
      toast.error("Could not start microphone recording");
    }
  }, [appSettings?.voice_input, activeExam?.language, language, setIsAssistantActive]);

  const stopRecording = () => {
    try {
      recognitionRef.current?.stop();
    } catch {
      // ignore
    }
    setIsRecording(false);
  };

  const handleDeleteExam = async (id) => {
    try {
      await mockTestService.remove(id);
      setPastTests((prev) => prev.filter((t) => (t.id || t._id) !== id));
      if ((activeExam?.id || activeExam?._id) === id) {
        setActiveExam(null);
        navigate(ROUTES["ai-teacher"], { replace: true });
      }
      invalidateScope?.("analytics");
      toast.success("Mock test deleted");
    } catch {
      toast.error("Failed to delete test");
    }
  };

  const isCompleted = activeExam?.status === "Completed";
  const isActive = activeExam && !isCompleted;

  return (
    <div className="flex h-full flex-col bg-slate-50 dark:bg-slate-900 overflow-hidden">
      <div className="flex flex-wrap min-h-16 shrink-0 items-center justify-between border-b border-slate-200 bg-white px-5 py-3 dark:border-slate-800 dark:bg-slate-900/50 gap-3">
        <div className="flex items-center gap-3">
          <GraduationCap className="h-6 w-6 text-primary-500" />
          <div>
            <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
              AI Teacher Oral Mock Test
            </h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Persistent rubric-scored oral exams with voice &amp; multilingual support
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setShowHistory((v) => !v);
              loadPastTests();
            }}
            className="flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-200"
          >
            <FolderOpen className="h-3.5 w-3.5" />
            History ({pastTests.length})
          </button>

          {!isActive && (
            <>
              <select
                value={sourceMode}
                onChange={(e) => setSourceMode(e.target.value)}
                className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5 text-xs text-slate-700 dark:text-slate-200"
              >
                <option value="document">From Document</option>
                <option value="note">From Saved Note</option>
              </select>
              {sourceMode === "document" ? (
                <select
                  value={selectedDoc}
                  onChange={(e) => setSelectedDoc(e.target.value)}
                  className="max-w-[160px] rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5 text-xs text-slate-700 dark:text-slate-200"
                >
                  <option value="" disabled>
                    {completedDocuments.length === 0 ? "No ready docs" : "Select Document"}
                  </option>
                  {completedDocuments.map((doc) => (
                    <option key={doc.id || doc._id} value={doc.id || doc._id}>
                      {doc.original_name || doc.file_name || doc.name}
                    </option>
                  ))}
                </select>
              ) : (
                <select
                  value={selectedNoteId}
                  onChange={(e) => setSelectedNoteId(e.target.value)}
                  className="max-w-[160px] rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2.5 py-1.5 text-xs text-slate-700 dark:text-slate-200"
                >
                  <option value="" disabled>Select Note</option>
                  {savedNotes.map((n) => (
                    <option key={n.id || n._id} value={n.id || n._id}>{n.title}</option>
                  ))}
                </select>
              )}

              <select
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2 py-1.5 text-xs text-slate-700 dark:text-slate-200"
                aria-label="Test Language"
              >
                <option value="English">English</option>
                <option value="Hindi">Hindi</option>
                <option value="Marathi">Marathi</option>
              </select>

              <select
                value={difficulty}
                onChange={(e) => setDifficulty(e.target.value)}
                className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2 py-1.5 text-xs text-slate-700 dark:text-slate-200"
              >
                <option value="Easy">Easy</option>
                <option value="Medium">Medium</option>
                <option value="Hard">Hard</option>
              </select>

              <select
                value={maxQuestions}
                onChange={(e) => setMaxQuestions(Number(e.target.value))}
                className="rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-2 py-1.5 text-xs text-slate-700 dark:text-slate-200"
              >
                <option value={3}>3 Qs</option>
                <option value={5}>5 Qs</option>
                <option value={8}>8 Qs</option>
                <option value={10}>10 Qs</option>
              </select>

              <button
                type="button"
                onClick={() => startMockTest()}
                disabled={isTyping}
                className="flex items-center gap-1.5 rounded-lg bg-primary-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-primary-700 disabled:opacity-50"
              >
                <Play className="h-3.5 w-3.5" /> Start Test
              </button>
            </>
          )}

          {isActive && (
            <div className="flex items-center gap-2">
              <span className="chip bg-emerald-100 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-400">
                Active • Q{(activeExam.items || []).length + 1}/{activeExam.max_questions} • {activeExam.difficulty}
              </span>
              <button
                type="button"
                onClick={handleFinishEarly}
                disabled={isTyping}
                className="flex items-center gap-1 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
              >
                <Square className="h-3.5 w-3.5" /> Finish Exam
              </button>
            </div>
          )}
        </div>
      </div>

      <div className="flex flex-1 overflow-hidden">
        {showHistory && (
          <aside className="w-72 border-r border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 overflow-y-auto shrink-0 space-y-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-2">
              Past Oral Examinations
            </h3>
            {pastTests.length === 0 ? (
              <p className="text-xs text-slate-500">No examinations recorded yet.</p>
            ) : (
              pastTests.map((t) => {
                const tid = t.id || t._id;
                return (
                  <div
                    key={tid}
                    onClick={() => {
                      setActiveExam(t);
                      navigate(`${ROUTES["ai-teacher"]}/${tid}`, { replace: true });
                    }}
                    className={`rounded-xl border p-3 cursor-pointer transition ${
                      (activeExam?.id || activeExam?._id) === tid
                        ? "border-primary-500 bg-primary-50/60 dark:bg-primary-950/30"
                        : "border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-800"
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <p className="text-xs font-semibold text-slate-900 dark:text-white line-clamp-1">{t.title}</p>
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDeleteExam(tid);
                        }}
                        className="text-slate-400 hover:text-rose-500"
                        aria-label="Delete exam"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                    <p className="mt-1 text-[11px] text-slate-500">
                      {t.status} • {t.percentage ?? 0}% • {t.language}
                    </p>
                  </div>
                );
              })
            )}
          </aside>
        )}

        <div className="flex-1 flex flex-col overflow-hidden">
          <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-5">
            {!activeExam ? (
              <div className="h-full flex flex-col items-center justify-center text-center max-w-md mx-auto">
                <GraduationCap className="h-16 w-16 text-primary-500/80 mb-4" />
                <h2 className="text-xl font-semibold text-slate-900 dark:text-white">
                  Ready for Your Oral Examination?
                </h2>
                <p className="text-sm text-slate-500 dark:text-slate-400 mt-2">
                  Select a completed document or saved note, choose English/Hindi/Marathi, and start. Every answer is rubric-graded and saved to MongoDB so you can refresh or resume anytime.
                </p>
                <label className="mt-4 inline-flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={adaptiveDifficulty}
                    onChange={(e) => setAdaptiveDifficulty(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  Enable adaptive difficulty during exam
                </label>
              </div>
            ) : isCompleted ? (
              <div className="max-w-4xl mx-auto space-y-6">
                <div className="rounded-2xl bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 p-6 shadow-sm">
                  <div className="flex flex-wrap items-center justify-between gap-4">
                    <div className="flex items-center gap-3">
                      <div className="h-12 w-12 rounded-2xl bg-primary-100 dark:bg-primary-950/60 text-primary-600 dark:text-primary-400 flex items-center justify-center">
                        <Award className="h-6 w-6" />
                      </div>
                      <div>
                        <h2 className="text-lg font-bold text-slate-900 dark:text-white">{activeExam.title}</h2>
                        <p className="text-xs text-slate-500 dark:text-slate-400">
                          Status: {activeExam.status} • Performance: <strong className="text-primary-600 dark:text-primary-400">{activeExam.performance_level}</strong>
                        </p>
                      </div>
                    </div>
                    <div className="text-right">
                      <p className="text-3xl font-bold text-slate-900 dark:text-white">{activeExam.percentage}%</p>
                      <p className="text-xs text-slate-500">
                        {activeExam.total_score} / {activeExam.max_total_score} marks ({activeExam.correct_count}/{activeExam.attempted_questions} correct)
                      </p>
                    </div>
                  </div>

                  <div className="mt-5 grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900/50 p-3.5">
                      <h4 className="text-xs font-semibold text-emerald-800 dark:text-emerald-300 uppercase">Strong Topics</h4>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {(activeExam.strong_topics || []).length === 0 ? (
                          <span className="text-xs text-slate-500">None highlighted yet</span>
                        ) : (
                          activeExam.strong_topics.map((t) => (
                            <span key={t} className="chip bg-white dark:bg-slate-800 text-emerald-700 dark:text-emerald-300">{t}</span>
                          ))
                        )}
                      </div>
                    </div>
                    <div className="rounded-xl bg-amber-50/70 dark:bg-amber-950/30 border border-amber-200 dark:border-amber-900/50 p-3.5">
                      <h4 className="text-xs font-semibold text-amber-800 dark:text-amber-300 uppercase">Weak Topics to Revise</h4>
                      <div className="mt-2 flex flex-wrap gap-1.5">
                        {(activeExam.weak_topics || []).length === 0 ? (
                          <span className="text-xs text-slate-500">No weak areas detected</span>
                        ) : (
                          activeExam.weak_topics.map((t) => (
                            <span key={t} className="chip bg-white dark:bg-slate-800 text-amber-700 dark:text-amber-300">{t}</span>
                          ))
                        )}
                      </div>
                    </div>
                  </div>

                  <div className="mt-5 flex flex-wrap items-center gap-2 pt-4 border-t border-slate-100 dark:border-slate-700">
                    <button
                      type="button"
                      onClick={() => {
                        setActiveExam(null);
                        navigate(ROUTES["ai-teacher"], { replace: true });
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-primary-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-primary-700"
                    >
                      <RotateCcw className="h-3.5 w-3.5" /> Start New Exam
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        navigate(ROUTES.chat, {
                          state: {
                            initialMessage: `Please explain these topics I struggled with in my oral exam: ${(activeExam.weak_topics || []).join(", ") || activeExam.title}`,
                          },
                        })
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-200"
                    >
                      <MessageSquare className="h-3.5 w-3.5" /> Review in AI Chat
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        navigate(ROUTES.quiz, {
                          state: {
                            topic: (activeExam.weak_topics || [])[0] || activeExam.title,
                            documentId: activeExam.document_id,
                          },
                        })
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-200"
                    >
                      <HelpCircle className="h-3.5 w-3.5" /> Quiz Weak Topics
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        navigate(ROUTES.flashcards, {
                          state: {
                            topic: (activeExam.weak_topics || [])[0] || activeExam.title,
                            documentId: activeExam.document_id,
                          },
                        })
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-200"
                    >
                      <Layers className="h-3.5 w-3.5" /> Flashcards from Mistakes
                    </button>
                    <button
                      type="button"
                      onClick={() =>
                        navigate(ROUTES.planner, {
                          state: { revisionTitle: `Revise weak topics: ${(activeExam.weak_topics || []).join(", ") || activeExam.title}` },
                        })
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 dark:border-slate-700 px-3 py-1.5 text-xs font-medium text-slate-700 dark:text-slate-200"
                    >
                      <Calendar className="h-3.5 w-3.5" /> Schedule Revision
                    </button>
                  </div>
                </div>

                <div className="space-y-3">
                  {(activeExam.items || []).map((it, i) => (
                    <div
                      key={i}
                      className="rounded-xl bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 p-4 space-y-2"
                    >
                      <div className="flex items-start justify-between gap-3">
                        <p className="text-sm font-semibold text-slate-900 dark:text-white">
                          Q{it.index || i + 1}: {it.question}
                        </p>
                        <span className="shrink-0 chip bg-primary-50 text-primary-700 dark:bg-primary-950/40 dark:text-primary-300">
                          {it.verdict} • {it.score}/{it.max_score}
                        </span>
                      </div>
                      <p className="text-xs text-slate-600 dark:text-slate-300">
                        <strong>Your Answer:</strong> {it.answer}
                      </p>
                      <p className="text-xs text-slate-700 dark:text-slate-200">{it.rubric_notes}</p>
                      {it.model_answer && (
                        <p className="text-xs text-emerald-700 dark:text-emerald-300">
                          <strong>Model Answer:</strong> {it.model_answer}
                        </p>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            ) : (
              <div className="max-w-4xl mx-auto space-y-4">
                {(activeExam.items || []).map((it, idx) => (
                  <div key={idx} className="space-y-3">
                    <div className="rounded-2xl bg-white dark:bg-slate-800 border border-slate-200 dark:border-slate-700 p-4 text-sm text-slate-900 dark:text-slate-100">
                      <span className="text-[11px] font-semibold uppercase text-primary-500 block mb-1">
                        Question {it.index || idx + 1} ({it.difficulty})
                      </span>
                      {it.question}
                    </div>
                    <div className="ml-auto max-w-[80%] rounded-2xl bg-primary-600 text-white px-4 py-3 text-sm">
                      {it.answer}
                    </div>
                    <div className="rounded-2xl bg-slate-100 dark:bg-slate-800/70 border border-slate-200 dark:border-slate-700 p-4 text-xs space-y-1.5">
                      <div className="flex items-center justify-between font-semibold text-slate-900 dark:text-white">
                        <span>Evaluation ({it.verdict})</span>
                        <span>{it.score} / {it.max_score}</span>
                      </div>
                      <p className="text-slate-700 dark:text-slate-200">{it.rubric_notes}</p>
                      {Array.isArray(it.missing_points) && it.missing_points.length > 0 && (
                        <p className="text-amber-700 dark:text-amber-300">
                          Missing: {it.missing_points.join("; ")}
                        </p>
                      )}
                    </div>
                  </div>
                ))}

                {activeExam.current_question && (
                  <motion.div
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    className="rounded-2xl bg-white dark:bg-slate-800 border-l-4 border-primary-500 border border-slate-200 dark:border-slate-700 p-5 shadow-sm"
                  >
                    <div className="flex items-center justify-between mb-2">
                      <span className="text-xs font-semibold uppercase tracking-wider text-primary-600 dark:text-primary-400">
                        Current Question ({(activeExam.items || []).length + 1} of {activeExam.max_questions})
                      </span>
                      <button
                        type="button"
                        onClick={() => speakText(activeExam.current_question, activeExam.language)}
                        className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-primary-600"
                      >
                        <Volume2 className="h-3.5 w-3.5" /> Repeat Audio
                      </button>
                    </div>
                    <div className="prose prose-sm dark:prose-invert max-w-none">
                      <ReactMarkdown remarkPlugins={[remarkGfm]}>{activeExam.current_question}</ReactMarkdown>
                    </div>
                  </motion.div>
                )}

                {helpMessages.map((hm) => (
                  <div
                    key={hm.id}
                    className="rounded-xl border border-amber-200 dark:border-amber-900/50 bg-amber-50/70 dark:bg-amber-950/30 p-3.5 text-xs text-slate-800 dark:text-slate-200"
                  >
                    <strong className="uppercase">{hm.mode}: </strong>
                    {hm.text}
                  </div>
                ))}

                {interimTranscript && (
                  <div className="ml-auto max-w-[75%] rounded-xl bg-primary-100 dark:bg-primary-900/40 px-4 py-2 text-xs italic text-primary-800 dark:text-primary-200">
                    Hearing: {interimTranscript}...
                  </div>
                )}
              </div>
            )}
          </div>

          {isActive && (
            <div className="border-t border-slate-200 bg-white p-3 sm:p-4 dark:border-slate-800 dark:bg-slate-900 space-y-2.5">
              <div className="flex flex-wrap items-center gap-2 max-w-4xl mx-auto">
                <button
                  type="button"
                  onClick={() => submitAnswer(activeExam.current_question || "Explain", "explain")}
                  disabled={isTyping || isRecording}
                  className="flex items-center gap-1 px-3 py-1 text-xs font-medium rounded-full bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300 border border-amber-200"
                >
                  <Sparkles className="h-3.5 w-3.5" /> Explain Question
                </button>
                <button
                  type="button"
                  onClick={() => submitAnswer(activeExam.current_question || "Hint", "hint")}
                  disabled={isTyping || isRecording}
                  className="flex items-center gap-1 px-3 py-1 text-xs font-medium rounded-full bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300 border border-blue-200"
                >
                  Give Hint
                </button>
                <button
                  type="button"
                  onClick={handleSkipQuestion}
                  disabled={isTyping || isRecording}
                  className="flex items-center gap-1 px-3 py-1 text-xs font-medium rounded-full bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700"
                >
                  <SkipForward className="h-3.5 w-3.5" /> Skip / Next
                </button>
              </div>

              {voiceCaptured && (
                <div className="max-w-4xl mx-auto flex items-center justify-between text-xs text-emerald-700 dark:text-emerald-300 bg-emerald-50 dark:bg-emerald-950/30 px-3 py-1.5 rounded-lg">
                  <span>Voice transcript ready — review or edit below before submitting, or re-record.</span>
                  <button
                    type="button"
                    onClick={() => {
                      setTextInput("");
                      setVoiceCaptured(false);
                    }}
                    className="underline font-medium"
                  >
                    Clear &amp; Re-record
                  </button>
                </div>
              )}

              <div className="flex items-end gap-2 max-w-4xl mx-auto">
                <button
                  type="button"
                  onClick={isRecording ? stopRecording : startRecording}
                  disabled={isTyping}
                  title={isRecording ? "Stop Recording" : "Speak Answer"}
                  className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-white shadow-sm transition ${
                    isRecording ? "bg-rose-500 animate-pulse" : "bg-primary-600 hover:bg-primary-700"
                  } disabled:opacity-50`}
                >
                  {isRecording ? <Square className="h-5 w-5" /> : <Mic className="h-5 w-5" />}
                </button>

                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (textInput.trim() && !isTyping) submitAnswer(textInput);
                  }}
                  className="flex flex-1 items-end gap-2"
                >
                  <textarea
                    rows={2}
                    value={textInput}
                    onChange={(e) => setTextInput(e.target.value)}
                    disabled={isTyping}
                    placeholder={
                      isRecording
                        ? "Listening... speak clearly into microphone"
                        : "Type or record your answer — you can edit voice text before submitting..."
                    }
                    className="flex-1 rounded-xl border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-800 px-3.5 py-2 text-sm text-slate-900 dark:text-white outline-none focus:border-primary-500"
                  />
                  <button
                    type="submit"
                    disabled={!textInput.trim() || isTyping || isRecording}
                    className="flex h-11 px-4 shrink-0 items-center justify-center gap-1.5 rounded-xl bg-primary-600 text-sm font-medium text-white hover:bg-primary-700 disabled:opacity-40"
                  >
                    <Send className="h-4 w-4" /> Submit
                  </button>
                </form>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};

export default AITeacherPage;
