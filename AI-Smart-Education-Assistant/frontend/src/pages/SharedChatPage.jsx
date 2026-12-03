import React, { useEffect, useState } from "react";
import { useParams, Link } from "react-router-dom";
import { BrainCircuit, ShieldCheck, AlertCircle, BookOpen } from "lucide-react";
import { chatService } from "@/services";
import { ROUTES } from "@/constants";

export const SharedChatPage = () => {
  const { shareId } = useParams();
  const [chat, setChat] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    chatService
      .getSharedSession(shareId)
      .then((res) => {
        if (!active) return;
        setChat(res?.data || res);
      })
      .catch((err) => {
        if (!active) return;
        setError(err?.response?.data?.detail || "This shared link is unavailable or revoked.");
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [shareId]);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 dark:bg-slate-950 text-slate-600 dark:text-slate-300">
        Loading shared conversation...
      </div>
    );
  }

  if (error || !chat) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 dark:bg-slate-950 p-4">
        <div className="max-w-md w-full rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-6 text-center shadow-lg">
          <AlertCircle className="h-10 w-10 text-rose-500 mx-auto mb-3" />
          <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-100">
            Shared Chat Unavailable
          </h1>
          <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">
            {error || "This link may have expired or been revoked by the owner."}
          </p>
          <Link
            to={ROUTES.login}
            className="mt-5 inline-flex items-center gap-2 rounded-xl bg-primary-600 px-4 py-2 text-sm font-medium text-white hover:bg-primary-700"
          >
            Go to LearnFlow AI
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100 py-8 px-4">
      <div className="max-w-3xl mx-auto">
        <header className="mb-6 rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 p-5 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            <div className="h-10 w-10 rounded-xl bg-primary-600 text-white flex items-center justify-center shrink-0">
              <BrainCircuit className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <h1 className="truncate text-lg font-bold">{chat.title}</h1>
              <p className="text-xs text-slate-500 dark:text-slate-400 flex items-center gap-1.5">
                <BookOpen className="h-3.5 w-3.5" />
                Shared Read-Only Study Conversation
              </p>
            </div>
          </div>
          <Link
            to={ROUTES.login}
            className="shrink-0 rounded-xl bg-primary-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-primary-700"
          >
            Open App
          </Link>
        </header>

        {Array.isArray(chat.topics) && chat.topics.length > 0 && (
          <div className="mb-4 flex flex-wrap gap-1.5">
            {chat.topics.map((t) => (
              <span
                key={t}
                className="chip bg-primary-50 text-primary-700 dark:bg-primary-950/50 dark:text-primary-300 border border-primary-100 dark:border-primary-900/40"
              >
                {t}
              </span>
            ))}
          </div>
        )}

        <div className="space-y-4">
          {(chat.messages || []).map((m, i) => (
            <div
              key={m.id || i}
              className={
                m.role === "user"
                  ? "ml-auto max-w-[85%] rounded-2xl bg-primary-600 text-white px-4 py-3 text-sm whitespace-pre-wrap"
                  : "max-w-[92%] rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 px-4 py-3 text-sm whitespace-pre-wrap"
              }
            >
              <div>{m.content}</div>
              {m.role === "assistant" && m.grounded && Array.isArray(m.citations) && m.citations.length > 0 && (
                <div className="mt-2 pt-2 border-t border-slate-200 dark:border-slate-800 flex items-center gap-1.5 text-xs text-emerald-600 dark:text-emerald-400">
                  <ShieldCheck className="h-3.5 w-3.5" />
                  Grounded in {m.citations.length} source{m.citations.length === 1 ? "" : "s"}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
