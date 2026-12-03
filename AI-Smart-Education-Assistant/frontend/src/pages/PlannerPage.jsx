import React, { useState, useEffect, useMemo, useCallback } from "react";
import { useNavigate } from "react-router-dom";
import { motion, AnimatePresence } from "framer-motion";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
} from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import {
  CalendarCheck,
  Sparkles,
  Clock,
  Target,
  Plus,
  CheckCircle2,
  Circle,
  Trash2,
  Edit2,
  LayoutDashboard,
  ListTodo,
  CalendarDays,
  ChevronLeft,
  ChevronRight,
  X,
  Check,
  Bell,
  AlertTriangle,
} from "lucide-react";
import { Button } from "@/components/ui/Button";
import { toast } from "@/components/ui/Toast";
import { plannerService, subjectService } from "@/services";
import { useAuth } from "@/contexts/AuthContext";
import { useApp } from "@/contexts/AppContext";

const unwrap = (res) => res?.data?.data ?? res?.data ?? res;

const getLocalDateStr = (d = new Date()) => {
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, "0");
  const day = String(d.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};

const parseLocalDate = (dateStr) => {
  if (!dateStr) return new Date();
  const ymd = String(dateStr).split("T")[0];
  const [y, m, d] = ymd.split("-").map(Number);
  if (y && m && d) return new Date(y, m - 1, d);
  return new Date(dateStr);
};

const toMinutes = (hhmm) => {
  const [h, m] = String(hhmm || "09:00")
    .split(":")
    .map((n) => parseInt(n, 10) || 0);
  return h * 60 + m;
};

const addMinutesToTime = (hhmm, mins) => {
  const total = Math.min(23 * 60 + 59, Math.max(0, toMinutes(hhmm) + (Number(mins) || 60)));
  return `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;
};

const isCompleted = (t) => Boolean(t?.completed) || String(t?.status || "").toLowerCase() === "completed";

const TaskModal = ({ editingTask, subjects, existingTasks, onClose, onSave }) => {
  const todayStr = getLocalDateStr();
  const initialStart = editingTask?.start_time || editingTask?.time || "09:00";
  const initialDur = Number(editingTask?.duration_minutes ?? editingTask?.duration ?? 60);
  const initialEnd = editingTask?.end_time || addMinutesToTime(initialStart, initialDur);

  const [formData, setFormData] = useState({
    title: editingTask?.title || "",
    description: editingTask?.description || "",
    subject: editingTask?.subject || "",
    priority: editingTask?.priority || "Medium",
    date: (editingTask?.date || todayStr).split("T")[0],
    deadline: (editingTask?.deadline || "").split("T")[0],
    start_time: initialStart,
    end_time: initialEnd,
  });
  const [formError, setFormError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const computedMinutes = Math.max(0, toMinutes(formData.end_time) - toMinutes(formData.start_time));

  const handleSubmit = async () => {
    setFormError("");
    if (!formData.title.trim()) {
      setFormError("Task title is required.");
      return;
    }
    const isNewOrPending = !editingTask || !isCompleted(editingTask);
    if (isNewOrPending && formData.date < todayStr) {
      setFormError("Scheduled date cannot be in the past.");
      return;
    }
    if (formData.deadline) {
      if (isNewOrPending && formData.deadline < todayStr) {
        setFormError("Deadline cannot be in the past.");
        return;
      }
      if (formData.deadline < formData.date) {
        setFormError("Deadline cannot be earlier than the scheduled date.");
        return;
      }
    }
    const sMin = toMinutes(formData.start_time);
    const eMin = toMinutes(formData.end_time);
    if (eMin <= sMin) {
      setFormError("End time must be after start time.");
      return;
    }

    // Check overlap against existing non-completed tasks on same date
    const conflict = (existingTasks || []).find((t) => {
      if (editingTask && t.id === editingTask.id) return false;
      if (isCompleted(t)) return false;
      if (String(t.date || "").split("T")[0] !== formData.date) return false;
      const tStart = toMinutes(t.start_time || t.time || "09:00");
      const tDur = Number(t.duration_minutes ?? t.duration ?? 60);
      const tEnd = t.end_time ? toMinutes(t.end_time) : tStart + tDur;
      return sMin < tEnd && eMin > tStart;
    });
    if (conflict) {
      setFormError(
        `Time conflict with "${conflict.title}" (${conflict.start_time || conflict.time || "09:00"}–${conflict.end_time || addMinutesToTime(conflict.start_time || conflict.time || "09:00", conflict.duration_minutes ?? conflict.duration ?? 60)}).`,
      );
      return;
    }

    setSubmitting(true);
    try {
      await onSave({
        ...formData,
        deadline: formData.deadline || null,
        time: formData.start_time,
        duration_minutes: eMin - sMin,
        duration: eMin - sMin,
      });
    } catch (err) {
      setFormError(err?.message || "Failed to save task.");
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-sm p-4">
      <motion.div
        initial={{ opacity: 0, scale: 0.96 }}
        animate={{ opacity: 1, scale: 1 }}
        className="bg-white dark:bg-slate-900 rounded-xl shadow-xl w-full max-w-lg overflow-hidden border border-slate-200 dark:border-slate-800"
      >
        <div className="flex justify-between items-center p-4 border-b border-slate-200 dark:border-slate-800">
          <h3 className="font-semibold text-lg text-slate-900 dark:text-white">
            {editingTask ? "Edit Task" : "Create Study Task"}
          </h3>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            className="text-slate-500 hover:text-slate-700 dark:hover:text-slate-300"
          >
            <X className="w-5 h-5" />
          </button>
        </div>
        <div className="p-4 space-y-3.5 max-h-[80vh] overflow-y-auto">
          {formError && (
            <div className="rounded-lg border border-rose-300 bg-rose-50 dark:border-rose-900 dark:bg-rose-950/30 p-2.5 text-xs text-rose-700 dark:text-rose-300 flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{formError}</span>
            </div>
          )}
          <div>
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
              Title *
            </label>
            <input
              type="text"
              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 p-2 bg-transparent text-sm text-slate-900 dark:text-white focus:ring-2 focus:ring-primary-500 outline-none"
              value={formData.title}
              onChange={(e) => setFormData({ ...formData, title: e.target.value })}
              placeholder="e.g. Read Chapter 5: Thermodynamics"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
              Description (Optional)
            </label>
            <textarea
              rows={2}
              className="w-full rounded-lg border border-slate-300 dark:border-slate-700 p-2 bg-transparent text-sm text-slate-900 dark:text-white focus:ring-2 focus:ring-primary-500 outline-none"
              value={formData.description}
              onChange={(e) => setFormData({ ...formData, description: e.target.value })}
              placeholder="Practice problems 1-15 and review key formulas"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                Subject
              </label>
              <input
                type="text"
                list="planner-subject-list"
                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 p-2 bg-transparent text-sm text-slate-900 dark:text-white focus:ring-2 focus:ring-primary-500 outline-none"
                value={formData.subject}
                onChange={(e) => setFormData({ ...formData, subject: e.target.value })}
                placeholder="Select or type subject"
              />
              <datalist id="planner-subject-list">
                {subjects.map((s) => (
                  <option key={s.id || s._id} value={s.subject_name} />
                ))}
              </datalist>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                Priority
              </label>
              <select
                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 p-2 bg-white dark:bg-slate-800 text-sm text-slate-900 dark:text-white focus:ring-2 focus:ring-primary-500 outline-none"
                value={formData.priority}
                onChange={(e) => setFormData({ ...formData, priority: e.target.value })}
              >
                <option value="High">High</option>
                <option value="Medium">Medium</option>
                <option value="Low">Low</option>
              </select>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                Scheduled Date
              </label>
              <input
                type="date"
                min={!editingTask ? todayStr : undefined}
                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 p-2 bg-transparent text-sm text-slate-900 dark:text-white focus:ring-2 focus:ring-primary-500 outline-none"
                value={formData.date}
                onChange={(e) => setFormData({ ...formData, date: e.target.value })}
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                Deadline (Optional)
              </label>
              <input
                type="date"
                min={formData.date || todayStr}
                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 p-2 bg-transparent text-sm text-slate-900 dark:text-white focus:ring-2 focus:ring-primary-500 outline-none"
                value={formData.deadline}
                onChange={(e) => setFormData({ ...formData, deadline: e.target.value })}
              />
            </div>
          </div>
          <div className="grid grid-cols-3 gap-3 items-end">
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                Start Time
              </label>
              <input
                type="time"
                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 p-2 bg-transparent text-sm text-slate-900 dark:text-white focus:ring-2 focus:ring-primary-500 outline-none"
                value={formData.start_time}
                onChange={(e) => setFormData({ ...formData, start_time: e.target.value })}
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-600 dark:text-slate-300 mb-1">
                End Time
              </label>
              <input
                type="time"
                className="w-full rounded-lg border border-slate-300 dark:border-slate-700 p-2 bg-transparent text-sm text-slate-900 dark:text-white focus:ring-2 focus:ring-primary-500 outline-none"
                value={formData.end_time}
                onChange={(e) => setFormData({ ...formData, end_time: e.target.value })}
              />
            </div>
            <div className="rounded-lg bg-slate-100 dark:bg-slate-800 px-3 py-2 text-center">
              <div className="text-[10px] uppercase text-slate-500">Duration</div>
              <div className="text-sm font-semibold text-slate-800 dark:text-slate-200">
                {computedMinutes > 0 ? `${computedMinutes}m` : "Invalid"}
              </div>
            </div>
          </div>
          <div className="flex gap-2 justify-end pt-3">
            <Button variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button
              variant="primary"
              loading={submitting}
              onClick={handleSubmit}
              disabled={!formData.title.trim() || submitting}
            >
              Save Task
            </Button>
          </div>
        </div>
      </motion.div>
    </div>
  );
};

export const PlannerPage = () => {
  const navigate = useNavigate();
  const { user } = useAuth();
  const { appSettings, invalidateScope } = useApp();

  const dailyGoalHours = Number(user?.daily_study_goal || 2);

  const [plans, setPlans] = useState([]);
  const [planner, setPlanner] = useState(null);
  const [tasks, setTasks] = useState([]);
  const [subjects, setSubjects] = useState([]);
  const [loading, setLoading] = useState(true);
  const [view, setView] = useState("dashboard"); // "dashboard" | "timeline" | "calendar"
  const [calendarMode, setCalendarMode] = useState("week"); // "day" | "week" | "month"
  const [calendarAnchor, setCalendarAnchor] = useState(() => new Date());
  const [historyFilter, setHistoryFilter] = useState("all"); // "all" | "active" | "completed"

  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingTask, setEditingTask] = useState(null);
  const [deletingTask, setDeletingTask] = useState(null);

  // AI Plan generator & draft editor
  const [aiTopicInput, setAiTopicInput] = useState("");
  const [aiDaysInput, setAiDaysInput] = useState(7);
  const [generatingPlan, setGeneratingPlan] = useState(false);
  const [aiDraftPlan, setAiDraftPlan] = useState(null); // { summary, tasks }
  const [savingDraft, setSavingDraft] = useState(false);

  const fetchPlanner = useCallback(async () => {
    try {
      setLoading(true);
      const [planRes, subjRes] = await Promise.allSettled([
        plannerService.list(),
        subjectService.list(),
      ]);

      if (subjRes.status === "fulfilled") {
        const sb = unwrap(subjRes.value);
        setSubjects(Array.isArray(sb) ? sb : []);
      }

      if (planRes.status === "fulfilled") {
        const list = Array.isArray(planRes.value?.data) ? planRes.value.data : [];
        if (list.length > 0) {
          setPlans(list);
          setPlanner(list[0]);
          // Flatten tasks from ALL user plans while tracking which plan owns which task
          const combined = list.flatMap((p) =>
            (p.study_schedule || []).map((t) => ({ ...t, _planId: p.id || p._id })),
          );
          setTasks(combined);
        } else {
          const nextMonth = new Date();
          nextMonth.setMonth(nextMonth.getMonth() + 1);
          const created = await plannerService.create({
            exam_date: getLocalDateStr(nextMonth),
            daily_hours: dailyGoalHours,
            study_schedule: [],
            idempotency_key: `default_plan_${user?.id || user?._id || "u"}`,
          });
          if (created?.data) {
            setPlans([created.data]);
            setPlanner(created.data);
            setTasks([]);
          }
        }
      }

      if (appSettings?.study_reminders !== false) {
        plannerService
          .syncReminders()
          .then((r) => {
            if (r?.data?.created > 0) {
              window.dispatchEvent(new Event("notifications-updated"));
            }
          })
          .catch(() => {});
      }
    } catch {
      toast.error("Failed to load planner data");
    } finally {
      setLoading(false);
    }
  }, [dailyGoalHours, user?.id, user?._id, appSettings?.study_reminders]);

  useEffect(() => {
    fetchPlanner();
  }, [fetchPlanner]);

  const saveTasksToBackend = async (updatedTasks) => {
    let targetPlanner = planner || plans[0];
    if (!targetPlanner?._id && !targetPlanner?.id) {
      const nextMonth = new Date();
      nextMonth.setMonth(nextMonth.getMonth() + 1);
      const created = await plannerService.create({
        exam_date: getLocalDateStr(nextMonth),
        daily_hours: dailyGoalHours,
        study_schedule: updatedTasks,
      });
      if (created?.data) {
        setPlanner(created.data);
        setPlans([created.data]);
        setTasks(created.data.study_schedule || updatedTasks);
        invalidateScope("analytics");
        return true;
      }
      return false;
    }
    const plannerId = targetPlanner._id || targetPlanner.id;
    const cleanPayload = updatedTasks.map(({ _planId, ...rest }) => rest);
    const res = await plannerService.update(plannerId, {
      study_schedule: cleanPayload,
      daily_hours: dailyGoalHours,
    });
    const updatedPlan = res?.data || { ...targetPlanner, study_schedule: cleanPayload };
    setPlanner(updatedPlan);
    setTasks(updatedPlan.study_schedule || cleanPayload);
    invalidateScope("analytics");
    return true;
  };

  const handleSaveTask = async (taskData) => {
    let updatedTasks = [...tasks];
    if (editingTask) {
      updatedTasks = updatedTasks.map((t) =>
        t.id === editingTask.id ? { ...t, ...taskData } : t,
      );
    } else {
      updatedTasks.push({
        id:
          typeof crypto !== "undefined" && crypto.randomUUID
            ? crypto.randomUUID()
            : Math.random().toString(36).slice(2, 11),
        status: "pending",
        completed: false,
        createdAt: new Date().toISOString(),
        ...taskData,
      });
    }
    await saveTasksToBackend(updatedTasks);
    toast.success(editingTask ? "Task updated successfully" : "Task created successfully");
    setIsModalOpen(false);
    setEditingTask(null);
  };

  const handleConfirmDeleteTask = async () => {
    if (!deletingTask) return;
    const updatedTasks = tasks.filter((t) => t.id !== deletingTask.id);
    try {
      await saveTasksToBackend(updatedTasks);
      setDeletingTask(null);
      toast.success("Task deleted");
    } catch (err) {
      toast.error(err?.message || "Failed to delete task");
    }
  };

  const handleToggleTask = async (id) => {
    const updatedTasks = tasks.map((t) => {
      if (t.id !== id) return t;
      const nextDone = !isCompleted(t);
      return {
        ...t,
        status: nextDone ? "completed" : "pending",
        completed: nextDone,
        completed_at: nextDone ? new Date().toISOString() : null,
      };
    });
    try {
      await saveTasksToBackend(updatedTasks);
      toast.success("Task status updated");
    } catch (err) {
      toast.error(err?.message || "Failed to update task");
    }
  };

  const handleGenerateAiPlan = async () => {
    const topics =
      aiTopicInput.trim() ||
      Array.from(new Set(tasks.map((t) => t.subject || t.title).filter(Boolean))).join(", ") ||
      subjects.map((s) => s.subject_name).slice(0, 4).join(", ") ||
      "Core Exam Topics";

    setGeneratingPlan(true);
    try {
      const res = await plannerService.generate({
        topics,
        days: Number(aiDaysInput) || 7,
        hours_per_day: dailyGoalHours,
        save: false,
      });
      const payload = unwrap(res);
      setAiDraftPlan({
        summary: payload?.summary || "Suggested AI study plan",
        tasks: Array.isArray(payload?.tasks) ? payload.tasks : [],
      });
      toast.success("AI Study Plan ready — review, edit, or save tasks below");
    } catch (err) {
      toast.error(err?.message || "Failed to generate AI plan");
    } finally {
      setGeneratingPlan(false);
    }
  };

  const handleSaveAiDraft = async () => {
    if (!aiDraftPlan?.tasks?.length || savingDraft) return;
    setSavingDraft(true);
    try {
      const merged = [...tasks, ...aiDraftPlan.tasks];
      await saveTasksToBackend(merged);
      setAiDraftPlan(null);
      toast.success("AI Study Plan saved to database!");
    } catch (err) {
      toast.error(err?.message || "Failed to save AI Study Plan (check for time conflicts)");
    } finally {
      setSavingDraft(false);
    }
  };

  const todayStr = getLocalDateStr();

  const stats = useMemo(() => {
    const completed = tasks.filter(isCompleted).length;
    const pending = tasks.filter((t) => !isCompleted(t)).length;
    const todaysTasks = tasks.filter((t) => String(t.date || "").split("T")[0] === todayStr);
    const todaysHours =
      todaysTasks.reduce((acc, t) => acc + (parseInt(t.duration_minutes ?? t.duration, 10) || 60), 0) / 60;
    const scheduledHours =
      tasks.reduce((acc, t) => acc + (parseInt(t.duration_minutes ?? t.duration, 10) || 60), 0) / 60;

    return {
      completed,
      pending,
      total: tasks.length,
      todaysHours: todaysHours.toFixed(1),
      scheduledHours: scheduledHours.toFixed(1),
      progress: tasks.length === 0 ? 0 : Math.round((completed / tasks.length) * 100),
    };
  }, [tasks, todayStr]);

  const sortedTasks = useMemo(() => {
    let list = [...tasks];
    if (historyFilter === "active") list = list.filter((t) => !isCompleted(t));
    if (historyFilter === "completed") list = list.filter(isCompleted);
    return list.sort((a, b) => {
      const dDiff = parseLocalDate(a.date).getTime() - parseLocalDate(b.date).getTime();
      if (dDiff !== 0) return dDiff;
      return toMinutes(a.start_time || a.time) - toMinutes(b.start_time || b.time);
    });
  }, [tasks, historyFilter]);

  const renderTaskRow = (task) => {
    const done = isCompleted(task);
    const startT = task.start_time || task.time || "09:00";
    const endT = task.end_time || addMinutesToTime(startT, task.duration_minutes ?? task.duration ?? 60);
    return (
      <div
        key={task.id}
        className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3 rounded-lg border border-slate-200 dark:border-slate-800 hover:bg-slate-50 dark:hover:bg-slate-900/50 transition-colors"
      >
        <div className="flex items-start gap-3">
          <button
            type="button"
            aria-label={done ? "Reopen task" : "Mark task complete"}
            onClick={() => handleToggleTask(task.id)}
            className="text-primary-600 hover:text-primary-700 mt-0.5"
          >
            {done ? <CheckCircle2 className="w-5 h-5" /> : <Circle className="w-5 h-5 text-slate-400" />}
          </button>
          <div>
            <h4 className={`font-medium text-sm ${done ? "line-through text-slate-400" : "text-slate-900 dark:text-slate-100"}`}>
              {task.title}
            </h4>
            {task.description && (
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{task.description}</p>
            )}
            <p className="text-xs text-slate-500 mt-0.5">
              {task.subject || "General"} · {startT}–{endT} ({task.duration_minutes ?? task.duration ?? 60}m)
              {task.deadline && task.deadline !== task.date ? ` · Due ${task.deadline}` : ""}
            </p>
          </div>
        </div>
        <div className="flex gap-2 items-center self-end sm:self-center">
          <span
            className={`text-[10px] uppercase tracking-wider font-bold px-2 py-1 rounded-full ${
              task.priority === "High"
                ? "bg-red-100 text-red-700 dark:bg-red-900/30 dark:text-red-400"
                : task.priority === "Medium"
                  ? "bg-amber-100 text-amber-700 dark:bg-amber-900/30 dark:text-amber-400"
                  : "bg-emerald-100 text-emerald-700 dark:bg-emerald-900/30 dark:text-emerald-400"
            }`}
          >
            {task.priority || "Medium"}
          </span>
          <button
            type="button"
            aria-label={`Edit ${task.title}`}
            onClick={() => {
              setEditingTask(task);
              setIsModalOpen(true);
            }}
            className="p-1.5 hover:bg-slate-200 dark:hover:bg-slate-800 rounded-md"
          >
            <Edit2 className="w-4 h-4 text-slate-500" />
          </button>
          <button
            type="button"
            aria-label={`Delete ${task.title}`}
            onClick={() => setDeletingTask(task)}
            className="p-1.5 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-md"
          >
            <Trash2 className="w-4 h-4 text-red-500" />
          </button>
        </div>
      </div>
    );
  };

  const renderAiDraftCard = () => {
    if (!aiDraftPlan) return null;
    return (
      <Card className="border-primary-300 dark:border-primary-800">
        <CardHeader className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <CardTitle className="flex items-center gap-2 text-base">
              <Sparkles className="w-4 h-4 text-primary-500" />
              Review & Edit AI Study Plan ({aiDraftPlan.tasks.length} tasks)
            </CardTitle>
            <CardDescription>{aiDraftPlan.summary}</CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" onClick={() => setAiDraftPlan(null)}>
              Discard
            </Button>
            <Button
              size="sm"
              variant="primary"
              loading={savingDraft}
              leftIcon={<Check className="w-4 h-4" />}
              disabled={aiDraftPlan.tasks.length === 0}
              onClick={handleSaveAiDraft}
            >
              Accept & Save All
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-2.5">
          {aiDraftPlan.tasks.map((dt, idx) => (
            <div
              key={dt.id || idx}
              className="grid grid-cols-1 md:grid-cols-12 gap-2 items-center rounded-xl border border-slate-200 dark:border-slate-700 p-2.5"
            >
              <input
                type="text"
                value={dt.title}
                onChange={(e) =>
                  setAiDraftPlan((prev) => ({
                    ...prev,
                    tasks: prev.tasks.map((item, i) => (i === idx ? { ...item, title: e.target.value } : item)),
                  }))
                }
                className="md:col-span-5 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-2.5 py-1.5 text-xs text-slate-900 dark:text-white"
              />
              <input
                type="date"
                value={dt.date}
                onChange={(e) =>
                  setAiDraftPlan((prev) => ({
                    ...prev,
                    tasks: prev.tasks.map((item, i) => (i === idx ? { ...item, date: e.target.value, task_date: e.target.value } : item)),
                  }))
                }
                className="md:col-span-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1.5 text-xs text-slate-900 dark:text-white"
              />
              <input
                type="time"
                value={dt.start_time}
                onChange={(e) =>
                  setAiDraftPlan((prev) => ({
                    ...prev,
                    tasks: prev.tasks.map((item, i) =>
                      i === idx
                        ? {
                            ...item,
                            start_time: e.target.value,
                            time: e.target.value,
                            end_time: addMinutesToTime(e.target.value, item.duration_minutes || 60),
                          }
                        : item,
                    ),
                  }))
                }
                className="md:col-span-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-transparent px-2 py-1.5 text-xs text-slate-900 dark:text-white"
              />
              <select
                value={dt.priority}
                onChange={(e) =>
                  setAiDraftPlan((prev) => ({
                    ...prev,
                    tasks: prev.tasks.map((item, i) => (i === idx ? { ...item, priority: e.target.value } : item)),
                  }))
                }
                className="md:col-span-2 rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2 py-1.5 text-xs text-slate-900 dark:text-white"
              >
                <option value="High">High</option>
                <option value="Medium">Medium</option>
                <option value="Low">Low</option>
              </select>
              <button
                type="button"
                aria-label="Remove suggested task"
                onClick={() =>
                  setAiDraftPlan((prev) => ({
                    ...prev,
                    tasks: prev.tasks.filter((_, i) => i !== idx),
                  }))
                }
                className="md:col-span-1 justify-self-end p-1.5 text-rose-500 hover:bg-rose-50 dark:hover:bg-rose-900/20 rounded-lg"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
          ))}
        </CardContent>
      </Card>
    );
  };

  const renderDashboard = () => {
    const todaysTasks = tasks
      .filter((t) => String(t.date || "").split("T")[0] === todayStr && !isCompleted(t))
      .sort((a, b) => toMinutes(a.start_time || a.time) - toMinutes(b.start_time || b.time));

    return (
      <div className="space-y-6">
        {renderAiDraftCard()}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="lg:col-span-2 space-y-6">
            <Card>
              <CardHeader className="flex flex-row items-center justify-between pb-2">
                <div>
                  <CardTitle>Today&apos;s Active Tasks ({todayStr})</CardTitle>
                  <CardDescription>
                    Daily Goal: {dailyGoalHours}h/day · Scheduled today: {stats.todaysHours}h
                  </CardDescription>
                </div>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => navigate("/profile")}
                  className="text-xs text-primary-600"
                >
                  Edit Daily Goal
                </Button>
              </CardHeader>
              <CardContent>
                {todaysTasks.length === 0 ? (
                  <EmptyState
                    icon={<Target className="h-8 w-8" />}
                    title="No pending tasks for today"
                    description="All tasks for today are done or add a new study block."
                    action={{
                      label: "Add Task",
                      onClick: () => setIsModalOpen(true),
                      variant: "primary",
                      icon: <Plus className="h-4 w-4" />,
                    }}
                  />
                ) : (
                  <div className="space-y-3">{todaysTasks.map(renderTaskRow)}</div>
                )}
              </CardContent>
            </Card>
          </div>

          <div className="space-y-6">
            <Card className="overflow-hidden">
              <CardHeader>
                <CardTitle>Study Progress</CardTitle>
              </CardHeader>
              <CardContent className="flex flex-col items-center justify-center py-6 relative">
                <div
                  className="relative w-36 h-36 flex items-center justify-center rounded-full shadow-inner"
                  style={{
                    background: `conic-gradient(#3b82f6 ${stats.progress}%, rgba(148,163,184,0.2) 0)`,
                  }}
                >
                  <div className="absolute inset-2 bg-white dark:bg-slate-950 rounded-full flex flex-col items-center justify-center shadow-sm">
                    <span className="text-4xl font-bold bg-clip-text text-transparent bg-gradient-to-r from-primary-600 to-accent-500">
                      {stats.progress}%
                    </span>
                  </div>
                </div>
                <p className="mt-5 text-sm font-medium text-slate-500 dark:text-slate-400">
                  {stats.completed} of {stats.total} tasks completed
                </p>
              </CardContent>
            </Card>
          </div>
        </div>
      </div>
    );
  };

  const renderTimeline = () => (
    <Card>
      <CardHeader className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <CardTitle>All Tasks (Timeline & History)</CardTitle>
          <CardDescription>Chronological study tasks across all plans</CardDescription>
        </div>
        <div className="flex items-center gap-1.5">
          {["all", "active", "completed"].map((f) => (
            <Button
              key={f}
              size="sm"
              variant={historyFilter === f ? "primary" : "outline"}
              onClick={() => setHistoryFilter(f)}
              className="capitalize"
            >
              {f}
            </Button>
          ))}
        </div>
      </CardHeader>
      <CardContent>
        {sortedTasks.length === 0 ? (
          <EmptyState title="No tasks in this view" description="Add a study task or adjust your filter." />
        ) : (
          <div className="space-y-3">
            {sortedTasks.map((t) => (
              <div key={t.id} className="space-y-1">
                <div className="text-xs font-semibold text-primary-600 dark:text-primary-400">
                  {t.date ? parseLocalDate(t.date).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" }) : ""}
                </div>
                {renderTaskRow(t)}
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );

  const shiftCalendar = (dir) => {
    const d = new Date(calendarAnchor);
    if (calendarMode === "day") d.setDate(d.getDate() + dir);
    else if (calendarMode === "week") d.setDate(d.getDate() + dir * 7);
    else d.setMonth(d.getMonth() + dir);
    setCalendarAnchor(d);
  };

  const renderCalendar = () => {
    let dayList = [];
    if (calendarMode === "day") {
      dayList = [getLocalDateStr(calendarAnchor)];
    } else if (calendarMode === "week") {
      const start = new Date(calendarAnchor);
      start.setDate(start.getDate() - start.getDay());
      dayList = Array.from({ length: 7 }, (_, i) => {
        const d = new Date(start);
        d.setDate(start.getDate() + i);
        return getLocalDateStr(d);
      });
    } else {
      const year = calendarAnchor.getFullYear();
      const month = calendarAnchor.getMonth();
      const daysInMonth = new Date(year, month + 1, 0).getDate();
      dayList = Array.from({ length: daysInMonth }, (_, i) =>
        getLocalDateStr(new Date(year, month, i + 1)),
      );
    }

    return (
      <Card>
        <CardHeader className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <CardTitle>
              {calendarMode === "month"
                ? calendarAnchor.toLocaleDateString(undefined, { month: "long", year: "numeric" })
                : calendarMode === "week"
                  ? "Weekly Schedule"
                  : calendarAnchor.toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" })}
            </CardTitle>
            <CardDescription>Navigate across Day, Week, and Month views</CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {["day", "week", "month"].map((mode) => (
              <Button
                key={mode}
                size="sm"
                variant={calendarMode === mode ? "primary" : "outline"}
                onClick={() => setCalendarMode(mode)}
                className="capitalize"
              >
                {mode}
              </Button>
            ))}
            <div className="flex items-center gap-1 ml-1">
              <Button size="sm" variant="outline" aria-label="Previous period" onClick={() => shiftCalendar(-1)}>
                <ChevronLeft className="h-4 w-4" />
              </Button>
              <Button size="sm" variant="outline" onClick={() => setCalendarAnchor(new Date())}>
                Today
              </Button>
              <Button size="sm" variant="outline" aria-label="Next period" onClick={() => shiftCalendar(1)}>
                <ChevronRight className="h-4 w-4" />
              </Button>
            </div>
          </div>
        </CardHeader>
        <CardContent>
          <div
            className={`grid gap-3 ${
              calendarMode === "day"
                ? "grid-cols-1"
                : calendarMode === "week"
                  ? "grid-cols-1 sm:grid-cols-2 lg:grid-cols-7"
                  : "grid-cols-2 sm:grid-cols-4 lg:grid-cols-7"
            }`}
          >
            {dayList.map((dayStr) => {
              const dayTasks = tasks
                .filter((t) => String(t.date || "").split("T")[0] === dayStr)
                .sort((a, b) => toMinutes(a.start_time || a.time) - toMinutes(b.start_time || b.time));
              const dateObj = parseLocalDate(dayStr);
              const isToday = dayStr === todayStr;
              return (
                <div
                  key={dayStr}
                  className={`flex flex-col border rounded-xl p-3 min-h-[130px] ${
                    isToday
                      ? "border-primary-500 bg-primary-50/50 dark:bg-primary-950/20"
                      : "border-slate-200 dark:border-slate-800"
                  }`}
                >
                  <div className="flex items-center justify-between mb-2">
                    <span className={`text-xs font-bold ${isToday ? "text-primary-600" : "text-slate-700 dark:text-slate-300"}`}>
                      {dateObj.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}
                    </span>
                  </div>
                  <div className="space-y-1.5 flex-1">
                    {dayTasks.length === 0 ? (
                      <p className="text-[11px] text-slate-400 italic">No tasks</p>
                    ) : (
                      dayTasks.map((task) => (
                        <button
                          key={task.id}
                          type="button"
                          onClick={() => {
                            setEditingTask(task);
                            setIsModalOpen(true);
                          }}
                          className="w-full text-left bg-white dark:bg-slate-900 p-2 rounded-lg border border-slate-200 dark:border-slate-700 hover:border-primary-400 transition-colors"
                        >
                          <div className={`text-xs font-semibold truncate ${isCompleted(task) ? "line-through text-slate-400" : "text-slate-800 dark:text-slate-200"}`}>
                            {task.title}
                          </div>
                          <div className="text-[10px] text-slate-500 mt-0.5">
                            {task.start_time || task.time}–{task.end_time || addMinutesToTime(task.start_time || task.time, task.duration_minutes ?? task.duration ?? 60)}
                          </div>
                        </button>
                      ))
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </CardContent>
      </Card>
    );
  };

  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 pb-16">
      <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
        <div>
          <h1 className="text-3xl font-bold tracking-tight text-slate-900 dark:text-slate-100">
            Study Planner
          </h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400 flex items-center gap-2">
            <span>Conflict-free study scheduling synced to your Profile Daily Goal ({dailyGoalHours}h/day).</span>
            {appSettings?.study_reminders !== false && (
              <span className="inline-flex items-center gap-1 text-xs text-primary-600 dark:text-primary-400">
                <Bell className="h-3.5 w-3.5" /> Reminders On
              </span>
            )}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={aiTopicInput}
            onChange={(e) => setAiTopicInput(e.target.value)}
            placeholder="AI Plan topics (optional)"
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-1.5 text-xs text-slate-900 dark:text-white"
          />
          <select
            value={aiDaysInput}
            onChange={(e) => setAiDaysInput(Number(e.target.value))}
            aria-label="AI Plan days"
            className="rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-800 px-2 py-1.5 text-xs text-slate-900 dark:text-white"
          >
            <option value={3}>3 days</option>
            <option value={7}>7 days</option>
            <option value={14}>14 days</option>
          </select>
          <Button variant="outline" size="sm" loading={generatingPlan} onClick={handleGenerateAiPlan} leftIcon={<Sparkles className="h-4 w-4" />}>
            AI Plan
          </Button>
          <Button
            variant="primary"
            size="sm"
            onClick={() => {
              setEditingTask(null);
              setIsModalOpen(true);
            }}
            leftIcon={<Plus className="h-4 w-4" />}
          >
            New Task
          </Button>
        </div>
      </div>

      {/* View Switch + Stats */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1 bg-slate-100 dark:bg-slate-800/50 p-1 rounded-lg">
          <Button variant={view === "dashboard" ? "primary" : "ghost"} size="sm" onClick={() => setView("dashboard")} leftIcon={<LayoutDashboard className="h-4 w-4" />}>
            Dashboard
          </Button>
          <Button variant={view === "timeline" ? "primary" : "ghost"} size="sm" onClick={() => setView("timeline")} leftIcon={<ListTodo className="h-4 w-4" />}>
            Timeline
          </Button>
          <Button variant={view === "calendar" ? "primary" : "ghost"} size="sm" onClick={() => setView("calendar")} leftIcon={<CalendarDays className="h-4 w-4" />}>
            Calendar
          </Button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <Card className="border-t-4 border-t-primary-500">
          <CardContent className="p-5 flex items-center gap-4">
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-primary-50 text-primary-600 dark:bg-primary-900/30 dark:text-primary-400">
              <Target className="h-5 w-5" />
            </div>
            <div>
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400">Active Tasks</p>
              <p className="text-2xl font-bold text-slate-900 dark:text-slate-100">{stats.pending}</p>
            </div>
          </CardContent>
        </Card>
        <Card className="border-t-4 border-t-accent-500">
          <CardContent className="p-5 flex items-center gap-4">
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-accent-50 text-accent-600 dark:bg-accent-900/30 dark:text-accent-400">
              <CalendarCheck className="h-5 w-5" />
            </div>
            <div>
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400">Tasks Completed</p>
              <p className="text-2xl font-bold text-slate-900 dark:text-slate-100">{stats.completed}</p>
            </div>
          </CardContent>
        </Card>
        <Card className="border-t-4 border-t-secondary-500">
          <CardContent className="p-5 flex items-center gap-4">
            <div className="flex h-11 w-11 items-center justify-center rounded-2xl bg-secondary-50 text-secondary-600 dark:bg-secondary-900/30 dark:text-secondary-400">
              <Clock className="h-5 w-5" />
            </div>
            <div>
              <p className="text-xs font-medium text-slate-500 dark:text-slate-400">Scheduled Hours</p>
              <p className="text-2xl font-bold text-slate-900 dark:text-slate-100">{stats.scheduledHours}h</p>
            </div>
          </CardContent>
        </Card>
      </div>

      {loading ? (
        <div className="flex flex-col items-center justify-center py-20 space-y-3">
          <div className="w-10 h-10 border-4 border-primary-500 border-t-transparent rounded-full animate-spin" />
          <p className="text-slate-500 text-sm">Loading your study plans...</p>
        </div>
      ) : (
        <AnimatePresence mode="wait">
          <motion.div
            key={view}
            initial={{ opacity: 0, y: 8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            transition={{ duration: 0.18 }}
          >
            {view === "dashboard" && renderDashboard()}
            {view === "timeline" && renderTimeline()}
            {view === "calendar" && renderCalendar()}
          </motion.div>
        </AnimatePresence>
      )}

      {isModalOpen && (
        <TaskModal
          editingTask={editingTask}
          subjects={subjects}
          existingTasks={tasks}
          onClose={() => {
            setIsModalOpen(false);
            setEditingTask(null);
          }}
          onSave={handleSaveTask}
        />
      )}

      {deletingTask && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-6 space-y-4 shadow-xl">
            <h3 className="text-lg font-bold text-slate-900 dark:text-white">Delete Study Task?</h3>
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Remove &ldquo;{deletingTask.title}&rdquo; from your study planner?
            </p>
            <div className="flex justify-end gap-2">
              <Button variant="outline" onClick={() => setDeletingTask(null)}>
                Cancel
              </Button>
              <Button variant="primary" className="bg-rose-600 hover:bg-rose-700" onClick={handleConfirmDeleteTask}>
                Delete Task
              </Button>
            </div>
          </div>
        </div>
      )}
    </motion.div>
  );
};
