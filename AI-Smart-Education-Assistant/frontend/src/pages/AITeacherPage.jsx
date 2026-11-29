import React, { useState, useEffect, useRef, useCallback } from "react";
import { GraduationCap, Mic, Sparkles, Square, Play, FileText, Send } from "lucide-react";
import { motion, AnimatePresence } from "framer-motion";
import { toast } from "sonner";
import { aiService, documentService, chatService } from "@/services";
import { useParams } from "react-router-dom";
import { useSympraVoice } from "@/contexts/SympraVoiceContext";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { generateId } from "@/utils/format";

export const AITeacherPage = () => {
  const { sessionId } = useParams();

  const [messages, setMessages] = useState([]);
  const [isTyping, setIsTyping] = useState(false);
  const [documents, setDocuments] = useState([]);
  const [isDocumentsLoaded, setIsDocumentsLoaded] = useState(false);
  const [selectedDoc, setSelectedDoc] = useState("");
  const [isMockTestActive, setIsMockTestActive] = useState(false);
  const [currentSessionId, setCurrentSessionId] = useState(sessionId || null);
  const [textInput, setTextInput] = useState("");

  const [isRecording, setIsRecording] = useState(false);
  const [interimTranscript, setInterimTranscript] = useState("");

  const { currentTask, completeTask, setIsAssistantActive } = useSympraVoice();
  const taskHandledRef = useRef(null);
  const recognitionRef = useRef(null);
  const selectedDocRef = useRef(selectedDoc);
  const messagesRef = useRef(messages);
  const currentSessionIdRef = useRef(currentSessionId);
  const handleUserAnswerRef = useRef(null);

  useEffect(() => {
    selectedDocRef.current = selectedDoc;
  }, [selectedDoc]);

  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);

  useEffect(() => {
    currentSessionIdRef.current = currentSessionId;
  }, [currentSessionId]);

  const speakText = useCallback((text) => {
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
      const cleanText = text ? text.replace(/[*_~`#]/g, "").trim() : "";
      if (!cleanText) return;
      const utterance = new SpeechSynthesisUtterance(cleanText);
      const targetLang = "en-IN";
      utterance.lang = targetLang;

      const voices = window.speechSynthesis.getVoices();
      if (voices.length > 0) {
        let voice = voices.find(
          (v) => v.lang.includes(targetLang) && v.name.includes("Google"),
        );
        if (!voice) voice = voices.find((v) => v.lang.includes(targetLang));
        if (voice) {
          utterance.voice = voice;
          utterance.lang = voice.lang;
        }
      }

      window.speechSynthesis.speak(utterance);
    }
  }, []);

  const loadSession = useCallback(async (id) => {
    try {
      const res = await chatService.getSession(id);
      const session = res?.data || res;
      if (session) {
        const rawMsgs = Array.isArray(session.messages) ? session.messages : [];
        setMessages(
          rawMsgs.map((m, idx) => ({
            ...m,
            id: m.id || `loaded-${id}-${idx}`,
          })),
        );
        if (session.document_ids && session.document_ids.length > 0) {
          setSelectedDoc(session.document_ids[0]);
        }
        setCurrentSessionId(session.id || session._id || id);
        setIsMockTestActive(true);
      }
    } catch {
      toast.error("Failed to load session");
    }
  }, []);

  const fetchDocuments = useCallback(async () => {
    try {
      const res = await documentService.list();
      const docs = Array.isArray(res?.data) ? res.data : Array.isArray(res) ? res : [];
      const normalized = docs.map((d) => ({
        ...d,
        id: d.id || d._id,
        name: d.original_name || d.file_name || "Document",
      }));
      setDocuments(normalized);
      if (normalized.length > 0) {
        setSelectedDoc((prev) => prev || normalized[0].id);
      }
    } catch {
      toast.error("Failed to fetch documents");
    } finally {
      setIsDocumentsLoaded(true);
    }
  }, []);

  useEffect(() => {
    fetchDocuments();
    if (sessionId) {
      loadSession(sessionId);
    }
    if ("speechSynthesis" in window) {
      window.speechSynthesis.getVoices();
      window.speechSynthesis.onvoiceschanged = () => {
        window.speechSynthesis.getVoices();
      };
    }

    return () => {
      if (setIsAssistantActive) setIsAssistantActive(true);
      if ("speechSynthesis" in window) {
        window.speechSynthesis.cancel();
        window.speechSynthesis.onvoiceschanged = null;
      }
      if (recognitionRef.current) {
        try {
          recognitionRef.current.stop();
        } catch {
          // ignore cleanup stop errors
        }
      }
    };
  }, [sessionId, setIsAssistantActive, fetchDocuments, loadSession]);

  const startMockTest = useCallback(
    async (overrideDocId = null) => {
      const activeDocId = overrideDocId || selectedDocRef.current;
      if (!activeDocId) {
        toast.error("Please select a document first");
        return;
      }

      setMessages([]);
      setIsMockTestActive(true);
      setIsTyping(true);

      const newId = `sess-${generateId()}`;
      setCurrentSessionId(newId);

      let dbSessionId = newId;
      try {
        const doc = documents.find(
          (d) => d.id === activeDocId || d._id === activeDocId,
        );
        const docName = doc
          ? doc.original_name || doc.file_name || doc.name
          : "Document";
        const created = await chatService.createSession(
          `Mock Test: ${docName}`,
          [activeDocId],
          "Teacher",
        );
        const sessionData = created?.data || created;
        dbSessionId = sessionData?.id || sessionData?._id || newId;
        setCurrentSessionId(dbSessionId);
        currentSessionIdRef.current = dbSessionId;
      } catch (err) {
        console.error("Failed to create session in DB", err);
      }

      try {
        const res = await aiService.generateMockTestQuestion(
          activeDocId,
          "English",
          [],
        );
        const question =
          res?.data?.response ||
          res?.response ||
          "Welcome to the Mock Test! Let's start with the first question: What are the main concepts covered in your selected study document?";

        const newMsgs = [
          {
            id: generateId(),
            role: "assistant",
            content: question,
            isExamMode: true,
          },
        ];
        setMessages(newMsgs);

        if (dbSessionId && !String(dbSessionId).startsWith("sess-")) {
          await chatService
            .updateSession(dbSessionId, { messages: newMsgs })
            .catch(console.error);
        }

        speakText(question);
      } catch (error) {
        toast.error(error?.message || "Failed to start mock test");
        setIsMockTestActive(false);
      } finally {
        setIsTyping(false);
      }
    },
    [documents, speakText],
  );

  useEffect(() => {
    if (
      currentTask &&
      currentTask.intent === "AI_TEACHER_TEST" &&
      isDocumentsLoaded
    ) {
      if (taskHandledRef.current === currentTask.timestamp) return;
      taskHandledRef.current = currentTask.timestamp;

      let docToUse = selectedDocRef.current;
      if (!docToUse && documents.length > 0) {
        docToUse = documents[0].id || documents[0]._id;
        setSelectedDoc(docToUse);
      }
      const timer = setTimeout(() => {
        if (docToUse) startMockTest(docToUse);
        completeTask();
      }, 400);
      return () => clearTimeout(timer);
    }
  }, [currentTask, documents, isDocumentsLoaded, startMockTest, completeTask]);

  const handleUserAnswer = useCallback(
    async (answer) => {
      setIsRecording(false);
      setInterimTranscript("");
      setTextInput("");

      if (!answer || !answer.trim()) return;

      const userMsg = {
        id: generateId(),
        role: "user",
        content: answer.trim(),
      };
      const newMessages = [...messagesRef.current, userMsg];
      setMessages(newMessages);
      messagesRef.current = newMessages;
      setIsTyping(true);

      try {
        const history = newMessages.map((m) => ({
          role: m.role,
          content: m.content,
        }));

        const res = await aiService.evaluateMockTestAnswer(
          selectedDocRef.current,
          "English",
          answer,
          history,
        );
        const evaluation = res?.data?.response || res?.response;
        if (!evaluation) {
          throw new Error("No evaluation received from AI Teacher");
        }

        const aiMsg = {
          id: generateId(),
          role: "assistant",
          content: evaluation,
        };

        const finalMsgs = [...newMessages, aiMsg];
        setMessages(finalMsgs);
        messagesRef.current = finalMsgs;
        speakText(evaluation);

        const sessId = currentSessionIdRef.current;
        if (sessId && !String(sessId).startsWith("sess-")) {
          await chatService
            .updateSession(sessId, { messages: finalMsgs })
            .catch(console.error);
        }
      } catch (error) {
        toast.error(error?.message || "Failed to evaluate your answer");
      } finally {
        setIsTyping(false);
      }
    },
    [speakText],
  );

  useEffect(() => {
    handleUserAnswerRef.current = handleUserAnswer;
  }, [handleUserAnswer]);

  const stopMockTest = () => {
    setIsMockTestActive(false);
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    if (recognitionRef.current) {
      try {
        recognitionRef.current.stop();
      } catch {
        // ignore stop errors
      }
    }
    setIsRecording(false);
  };

  const startRecording = useCallback(() => {
    try {
      if (setIsAssistantActive) setIsAssistantActive(false);

      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      if (!SR) {
        toast.error(
          "Voice recognition not supported in your browser. You can type your answer below.",
        );
        return;
      }

      const recognition = new SR();
      recognition.continuous = false;
      recognition.interimResults = true;
      recognition.lang = "en-IN";

      recognition.onstart = () => {
        setIsRecording(true);
        if ("speechSynthesis" in window) window.speechSynthesis.cancel();
      };

      recognition.onresult = (event) => {
        let interimText = "";
        let finalText = "";
        for (let i = event.resultIndex; i < event.results.length; i++) {
          const res = event.results[i];
          if (res.isFinal) {
            finalText += res[0].transcript;
          } else {
            interimText += res[0].transcript;
          }
        }
        setInterimTranscript(interimText);

        if (finalText) {
          handleUserAnswerRef.current?.(finalText);
        }
      };

      recognition.onerror = (event) => {
        if (event.error !== "no-speech") {
          toast.error(
            `Voice error: ${event.error}. Please try typing your answer.`,
          );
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
      toast.error("Could not start recording. You can type your answer below.");
    }
  }, [setIsAssistantActive]);

  const stopRecording = () => {
    if (recognitionRef.current) {
      try {
        recognitionRef.current.stop();
      } catch {
        // ignore
      }
    }
  };

  return (
    <div className="flex h-full flex-col bg-slate-50 dark:bg-slate-900">
      <div className="flex flex-col sm:flex-row min-h-16 shrink-0 items-start sm:items-center justify-between border-b border-slate-200 bg-white px-6 py-4 sm:py-0 dark:border-slate-800 dark:bg-slate-900/50 gap-4">
        <div className="flex items-center">
          <GraduationCap className="h-6 w-6 text-primary-500 mr-3" />
          <div>
            <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
              AI Teacher Mock Test
            </h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Oral examination based on your documents
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 bg-slate-100 dark:bg-slate-800 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700">
            <FileText className="h-4 w-4 text-slate-500" />
            <select
              value={selectedDoc}
              onChange={(e) => setSelectedDoc(e.target.value)}
              disabled={isMockTestActive}
              className="bg-transparent text-sm text-slate-700 dark:text-slate-200 outline-none w-32 truncate"
            >
              <option value="" disabled>
                Select Document
              </option>
              {documents.map((doc) => (
                <option key={doc.id || doc._id} value={doc.id || doc._id}>
                  {doc.original_name || doc.file_name || doc.name}
                </option>
              ))}
            </select>
          </div>

          {!isMockTestActive ? (
            <button
              type="button"
              onClick={() => startMockTest()}
              disabled={!selectedDoc || isTyping}
              className="flex items-center gap-1.5 rounded-lg bg-primary-600 px-4 py-1.5 text-sm font-semibold text-white transition hover:bg-primary-700 disabled:opacity-50"
            >
              <Play className="h-4 w-4" /> Start Test
            </button>
          ) : (
            <button
              type="button"
              onClick={stopMockTest}
              className="flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-1.5 text-sm font-semibold text-white transition hover:bg-rose-700"
            >
              <Square className="h-4 w-4" /> End Test
            </button>
          )}
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-6">
        {!isMockTestActive && messages.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center opacity-50">
            <GraduationCap className="h-16 w-16 text-slate-400 mb-4" />
            <h2 className="text-xl font-medium text-slate-600 dark:text-slate-300">
              Ready for an Oral Exam?
            </h2>
            <p className="text-sm text-slate-500 mt-2 max-w-sm">
              Select a document above, then click Start Test. The AI will ask you
              questions using voice/text, and you can answer using voice or
              keyboard.
            </p>
          </div>
        ) : (
          <AnimatePresence initial={false}>
            {messages.map((msg, idx) => (
              <motion.div
                key={msg.id || idx}
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
              >
                <div
                  className={`flex max-w-[85%] sm:max-w-[75%] gap-3 ${msg.role === "user" ? "flex-row-reverse" : ""}`}
                >
                  <div
                    className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${msg.role === "user" ? "bg-primary-600 text-white" : "bg-gradient-to-br from-primary-500 to-secondary-500 text-white"}`}
                  >
                    {msg.role === "user" ? (
                      "U"
                    ) : (
                      <GraduationCap className="h-4 w-4" />
                    )}
                  </div>

                  <div
                    className={`flex flex-col ${msg.role === "user" ? "items-end" : "items-start"}`}
                  >
                    <div
                      className={`rounded-2xl px-5 py-3.5 text-[15px] leading-relaxed shadow-sm whitespace-pre-wrap ${msg.role === "user" ? "bg-primary-600 text-white rounded-tr-none" : "bg-white border border-slate-200 text-slate-800 dark:bg-slate-800 dark:border-slate-700 dark:text-slate-100 rounded-tl-none prose prose-sm dark:prose-invert max-w-none prose-p:my-1 prose-headings:my-2 prose-ul:my-1 prose-ol:my-1"}`}
                    >
                      {msg.role === "user" ? (
                        String(msg.content || "")
                      ) : (
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>
                          {String(msg.content || "")}
                        </ReactMarkdown>
                      )}
                    </div>
                  </div>
                </div>
              </motion.div>
            ))}

            {interimTranscript && (
              <motion.div
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                className="flex justify-end"
              >
                <div className="flex max-w-[85%] sm:max-w-[75%] gap-3 flex-row-reverse">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary-400 text-white opacity-70">
                    U
                  </div>
                  <div className="rounded-2xl px-5 py-3.5 text-[15px] leading-relaxed shadow-sm bg-primary-100 dark:bg-primary-900/40 text-primary-800 dark:text-primary-200 rounded-tr-none italic opacity-70">
                    {interimTranscript}...
                  </div>
                </div>
              </motion.div>
            )}

            {isTyping && (
              <motion.div
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                className="flex justify-start"
              >
                <div className="flex max-w-[85%] gap-3">
                  <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gradient-to-br from-primary-500 to-secondary-500 text-white">
                    <GraduationCap className="h-4 w-4" />
                  </div>
                  <div className="flex items-center gap-1 rounded-2xl bg-white border border-slate-200 px-5 py-4 dark:bg-slate-800 dark:border-slate-700 rounded-tl-none shadow-sm">
                    <div
                      className="h-2 w-2 animate-bounce rounded-full bg-slate-400 dark:bg-slate-500"
                      style={{ animationDelay: "0ms" }}
                    />
                    <div
                      className="h-2 w-2 animate-bounce rounded-full bg-slate-400 dark:bg-slate-500"
                      style={{ animationDelay: "150ms" }}
                    />
                    <div
                      className="h-2 w-2 animate-bounce rounded-full bg-slate-400 dark:bg-slate-500"
                      style={{ animationDelay: "300ms" }}
                    />
                  </div>
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        )}
      </div>

      {isMockTestActive && (
        <div className="border-t border-slate-200 bg-white p-3 sm:p-4 dark:border-slate-800 dark:bg-slate-900 flex flex-col gap-2.5">
          <div className="flex flex-wrap items-center gap-2 max-w-4xl mx-auto w-full">
            <button
              type="button"
              onClick={() =>
                handleUserAnswer(
                  "Please explain this question and concept to me in detail.",
                )
              }
              disabled={isTyping || isRecording}
              className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-full bg-amber-50 dark:bg-amber-950/40 text-amber-700 dark:text-amber-300 border border-amber-200/80 dark:border-amber-800/60 hover:bg-amber-100 dark:hover:bg-amber-900/60 transition disabled:opacity-50 shadow-xs"
            >
              <Sparkles className="h-3.5 w-3.5 text-amber-500" />
              Explain Question (मला समजवून सांगा)
            </button>
            <button
              type="button"
              onClick={() =>
                handleUserAnswer(
                  "Can you give me a subtle hint to solve this question?",
                )
              }
              disabled={isTyping || isRecording}
              className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-full bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300 border border-blue-200/80 dark:border-blue-800/60 hover:bg-blue-100 dark:hover:bg-blue-900/60 transition disabled:opacity-50 shadow-xs"
            >
              💡 Give a Hint (इशारा द्या)
            </button>
            <button
              type="button"
              onClick={() => handleUserAnswer("Next question please.")}
              disabled={isTyping || isRecording}
              className="flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-full bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 border border-slate-200 dark:border-slate-700 hover:bg-slate-200 dark:hover:bg-slate-700 transition disabled:opacity-50 shadow-xs"
            >
              ➡️ Next Question (पुढील प्रश्न)
            </button>
          </div>

          <div className="flex items-center gap-2 max-w-4xl mx-auto w-full">
            <button
              type="button"
              onClick={isRecording ? stopRecording : startRecording}
              disabled={isTyping}
              title={isRecording ? "Stop Recording" : "Speak Answer"}
              className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-white shadow-sm transition-all ${
                isRecording
                  ? "bg-rose-500 hover:bg-rose-600 animate-pulse ring-4 ring-rose-500/30"
                  : "bg-primary-600 hover:bg-primary-700"
              } disabled:opacity-50 disabled:cursor-not-allowed`}
            >
              {isRecording ? (
                <Square className="h-5 w-5" />
              ) : (
                <Mic className="h-5 w-5" />
              )}
            </button>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (textInput.trim() && !isTyping) {
                  handleUserAnswer(textInput);
                }
              }}
              className="flex flex-1 items-center gap-2"
            >
              <input
                type="text"
                value={textInput}
                onChange={(e) => setTextInput(e.target.value)}
                disabled={isTyping || isRecording}
                placeholder={
                  isRecording
                    ? "Listening..."
                    : "Type your answer or use the microphone..."
                }
                className="flex-1 rounded-xl border border-slate-300 bg-slate-50 px-4 py-2.5 text-sm text-slate-900 outline-none focus:border-primary-500 focus:bg-white focus:ring-1 focus:ring-primary-500 dark:border-slate-700 dark:bg-slate-800 dark:text-white dark:focus:bg-slate-800 placeholder-slate-400"
              />
              <button
                type="submit"
                disabled={!textInput.trim() || isTyping || isRecording}
                className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary-600 text-white transition hover:bg-primary-700 disabled:opacity-40 disabled:cursor-not-allowed"
              >
                <Send className="h-5 w-5" />
              </button>
            </form>
          </div>
          <p className="text-xs text-center text-slate-400">
            {isRecording
              ? "Listening... Speak clearly into your microphone"
              : "Tip: You can either speak into the mic or type your answer above"}
          </p>
        </div>
      )}
    </div>
  );
};

export default AITeacherPage;
