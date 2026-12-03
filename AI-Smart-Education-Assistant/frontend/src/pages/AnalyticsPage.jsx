import React, { useEffect, useMemo, useState, useCallback } from "react";
import { motion } from "framer-motion";
import {
  ResponsiveContainer,
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  BarChart,
  Bar,
  PieChart,
  Pie,
  Cell,
  LineChart,
  Line,
} from "recharts";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
  StatCard,
} from "@/components/ui/Card";
import {
  Clock,
  FileText,
  Trophy,
  Activity,
  TrendingUp,
  Target,
  Layers,
  MessageSquare,
  Calendar,
  ChevronRight,
  BookOpen,
  AlertTriangle,
} from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Progress } from "@/components/ui/Progress";
import { ROUTES, SUBJECT_COLORS } from "@/constants";
import { useNavigate } from "react-router-dom";
import { analyticsService, plannerService } from "@/services";
import { useApp } from "@/contexts/AppContext";
import { toast } from "@/components/ui/Toast";

const DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const unwrap = (res) => res?.data?.data ?? res?.data ?? res;

export const AnalyticsPage = () => {
  const navigate = useNavigate();
  const { invalidationVersion } = useApp();

  const [timeframe, setTimeframe] = useState("Week"); // "Week" | "Month" | "Year" | "Custom"
  const [showCustomRange, setShowCustomRange] = useState(false);
  const [customStart, setCustomStart] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() - 30);
    return d.toISOString().split("T")[0];
  });
  const [customEnd, setCustomEnd] = useState(() => new Date().toISOString().split("T")[0]);
  const [rangeError, setRangeError] = useState("");
  const [loading, setLoading] = useState(true);
  const [overview, setOverview] = useState(null);
  const [tasks, setTasks] = useState([]);

  const daysForTimeframe = timeframe === "Year" ? 365 : timeframe === "Month" ? 30 : 7;

  const loadAnalytics = useCallback(async () => {
    setLoading(true);
    try {
      const [ovRes, planRes] = await Promise.allSettled([
        analyticsService.getOverview(timeframe === "Custom" ? 90 : daysForTimeframe),
        plannerService.list(),
      ]);

      if (ovRes.status === "fulfilled") {
        setOverview(unwrap(ovRes.value) || null);
      } else {
        toast.error("Failed to load analytics overview");
      }

      if (planRes.status === "fulfilled") {
        const data = unwrap(planRes.value);
        const plans = Array.isArray(data) ? data : [];
        const flattened = plans.flatMap((p) =>
          Array.isArray(p?.study_schedule) ? p.study_schedule : [p],
        );
        setTasks(flattened);
      }
    } catch {
      toast.error("Failed to load analytics data");
    } finally {
      setLoading(false);
    }
  }, [daysForTimeframe, timeframe]);

  useEffect(() => {
    loadAnalytics();
  }, [loadAnalytics, invalidationVersion]);

  const validateCustomRange = (sStr, eStr) => {
    if (sStr && eStr && sStr > eStr) {
      setRangeError("Start date cannot be after end date.");
      return false;
    }
    setRangeError("");
    return true;
  };

  const rangeBounds = useMemo(() => {
    const now = new Date();
    const end = new Date(now);
    end.setHours(23, 59, 59, 999);
    const start = new Date(now);
    if (timeframe === "Custom" && customStart && customEnd && customStart <= customEnd) {
      const s = new Date(customStart);
      const e = new Date(customEnd);
      e.setHours(23, 59, 59, 999);
      return { start: s, end: e };
    }
    if (timeframe === "Week") start.setDate(start.getDate() - 6);
    else if (timeframe === "Month") start.setDate(start.getDate() - 29);
    else start.setDate(start.getDate() - 364);
    start.setHours(0, 0, 0, 0);
    return { start, end };
  }, [timeframe, customStart, customEnd]);

  const inRange = useCallback(
    (dateStr) => {
      if (!dateStr) return false;
      const d = new Date(dateStr);
      if (Number.isNaN(d.getTime())) return false;
      return d >= rangeBounds.start && d <= rangeBounds.end;
    },
    [rangeBounds],
  );

  const studyTrendData = useMemo(() => {
    const daily = Array.isArray(overview?.daily_series) ? overview.daily_series : [];

    if (timeframe === "Year") {
      const buckets = Array.from({ length: 12 }, (_, idx) => {
        const d = new Date();
        d.setMonth(d.getMonth() - (11 - idx));
        return {
          key: `${d.getFullYear()}-${d.getMonth()}`,
          day: d.toLocaleDateString(undefined, { month: "short" }),
          hours: 0,
        };
      });
      daily.forEach((entry) => {
        const d = new Date(entry.date);
        const key = `${d.getFullYear()}-${d.getMonth()}`;
        const bucket = buckets.find((b) => b.key === key);
        if (bucket) {
          bucket.hours += Number(entry.study_hours || 0);
        }
      });
      return buckets.map((b) => ({ ...b, hours: Number(b.hours.toFixed(1)) }));
    }

    if (timeframe === "Custom") {
      const filteredDaily = daily.filter((e) => inRange(e.date));
      if (filteredDaily.length > 0) {
        return filteredDaily.map((e) => ({
          key: e.date,
          day: String(e.date).slice(5),
          hours: Number(Number(e.study_hours || 0).toFixed(1)),
        }));
      }
      // Fallback to flattened planner tasks inside custom bounds
      const map = new Map();
      tasks.forEach((t) => {
        const iso = String(t.completed_at || t.date || t.task_date || "").split("T")[0];
        if (!inRange(iso) || !(t.completed || t.status === "completed")) return;
        const prev = map.get(iso) || 0;
        map.set(iso, prev + (Number(t.duration_minutes ?? t.duration) || 60) / 60);
      });
      return Array.from(map.entries())
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([iso, hrs]) => ({ key: iso, day: iso.slice(5), hours: Number(hrs.toFixed(1)) }));
    }

    if (daily.length > 0) {
      return daily.map((entry) => {
        const d = new Date(`${entry.date}T00:00:00`);
        return {
          key: entry.date,
          day: timeframe === "Week" ? DAY_NAMES[d.getDay()] : String(entry.date).slice(5),
          hours: Number(Number(entry.study_hours || 0).toFixed(1)),
        };
      });
    }

    return [];
  }, [overview?.daily_series, timeframe, tasks, inRange]);

  const distributionData = useMemo(
    () => [
      { name: "Chats", value: Number(overview?.total_chats || 0), color: "#3b82f6" },
      { name: "Quizzes", value: Number(overview?.total_quizzes || 0), color: "#a855f7" },
      { name: "Flashcards", value: Number(overview?.total_flashcards || 0), color: "#22c55e" },
      { name: "Documents", value: Number(overview?.total_documents || 0), color: "#f97316" },
    ],
    [overview],
  );

  const quizHistory = useMemo(() => {
    const history = Array.isArray(overview?.quiz_history) ? overview.quiz_history : [];
    const filtered = timeframe === "Custom" ? history.filter((h) => inRange(h.date)) : history;
    return filtered.map((q, idx) => ({
      week: q.title ? q.title.slice(0, 12) : `Quiz ${idx + 1}`,
      score: Math.round(Number(q.percentage ?? 0)),
    }));
  }, [overview?.quiz_history, timeframe, inRange]);

  const quizImprovement = useMemo(() => {
    if (quizHistory.length < 2) return null;
    return Math.round(quizHistory[quizHistory.length - 1].score - quizHistory[0].score);
  }, [quizHistory]);

  // Strict server-derived subject scores (zero fake doc_count * 15 inflation!)
  const subjectScores = useMemo(() => {
    const serverStats = Array.isArray(overview?.subject_stats) ? overview.subject_stats : [];
    return serverStats.slice(0, 8).map((s, idx) => ({
      subject: s.subject_name,
      score: s.has_quiz_data ? Math.round(Number(s.mastery_score || 0)) : 0,
      hasQuizData: Boolean(s.has_quiz_data),
      color: SUBJECT_COLORS[idx % SUBJECT_COLORS.length],
    }));
  }, [overview?.subject_stats]);

  const totalStudyHours = Number(overview?.total_study_hours || 0).toFixed(1);
  const totalDocuments = Number(overview?.total_documents || 0);
  const totalSubjects = Number(overview?.total_subjects || 0);
  const totalQuizzes = Number(overview?.total_quizzes || 0);
  const quizAverage = Math.round(Number(overview?.quiz_average || 0));
  const learningStreak = Number(overview?.learning_streak || 0);
  const longestStreak = Number(overview?.longest_streak || 0);
  const totalMessages = Number(overview?.total_messages || 0);
  const totalFlashcards = Number(overview?.total_flashcards || 0);
  const totalFlashcardReviews = Number(overview?.total_flashcard_reviews || 0);
  const masteredFlashcards = Number(overview?.mastered_flashcards || 0);
  const completedTasks = Number(overview?.completed_tasks || 0);
  const totalTasks = Number(overview?.total_tasks || 0);
  const hasActivityMix = distributionData.some((d) => d.value > 0);

  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 pb-12">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100">Analytics</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Verified learning progress, mastery metrics, and streaks synced across your workspace
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-lg border border-slate-200 dark:border-slate-700 p-0.5 bg-slate-100 dark:bg-slate-800">
            {["Week", "Month", "Year"].map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => {
                  setRangeError("");
                  setTimeframe(f);
                  setShowCustomRange(false);
                }}
                className={
                  "px-3 py-1.5 text-xs font-medium rounded-md transition-all " +
                  (timeframe === f
                    ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100 shadow-sm"
                    : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100")
                }
              >
                {f}
              </button>
            ))}
          </div>
          <Button
            variant={timeframe === "Custom" ? "primary" : "outline"}
            leftIcon={<Calendar className="h-4 w-4" />}
            onClick={() => setShowCustomRange((prev) => !prev)}
          >
            Custom Range
          </Button>
        </div>
      </div>

      {showCustomRange && (
        <Card className="p-4">
          <div className="flex flex-wrap items-end gap-4">
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">From</label>
              <input
                type="date"
                value={customStart}
                onChange={(e) => {
                  const val = e.target.value;
                  setCustomStart(val);
                  if (validateCustomRange(val, customEnd)) {
                    setTimeframe("Custom");
                  }
                }}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">To</label>
              <input
                type="date"
                value={customEnd}
                onChange={(e) => {
                  const val = e.target.value;
                  setCustomEnd(val);
                  if (validateCustomRange(customStart, val)) {
                    setTimeframe("Custom");
                  }
                }}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
            <Button
              size="sm"
              disabled={Boolean(rangeError)}
              onClick={() => {
                if (validateCustomRange(customStart, customEnd)) {
                  setTimeframe("Custom");
                  setShowCustomRange(false);
                } else {
                  toast.error("Start date cannot be after end date");
                }
              }}
            >
              Apply
            </Button>
          </div>
          {rangeError && (
            <p className="mt-2 text-xs text-rose-600 dark:text-rose-400 flex items-center gap-1">
              <AlertTriangle className="h-3.5 w-3.5" /> {rangeError}
            </p>
          )}
        </Card>
      )}

      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          title="Total Study Hours"
          value={loading ? "..." : `${totalStudyHours}h`}
          description="verified study & task time"
          icon={<Clock className="h-6 w-6" />}
          color="primary"
        />
        <StatCard
          title="Documents Ready"
          value={loading ? "..." : totalDocuments}
          description={`across ${totalSubjects} subject${totalSubjects === 1 ? "" : "s"}`}
          icon={<FileText className="h-6 w-6" />}
          color="secondary"
        />
        <StatCard
          title="Quizzes Completed"
          value={loading ? "..." : totalQuizzes}
          description={`avg. score ${quizAverage}%`}
          icon={<Trophy className="h-6 w-6" />}
          color="accent"
        />
        <StatCard
          title="Current Streak"
          value={loading ? "..." : `${learningStreak} days`}
          description={`best streak: ${longestStreak} days`}
          icon={<Target className="h-6 w-6" />}
          color="warning"
        />
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <div className="flex items-center justify-between">
              <div>
                <CardTitle>Study Time Trend</CardTitle>
                <CardDescription>Hours studied ({timeframe.toLowerCase()})</CardDescription>
              </div>
              <Button variant="ghost" size="sm" rightIcon={<ChevronRight className="h-4 w-4" />} onClick={() => navigate(ROUTES.dashboard)}>
                Details
              </Button>
            </div>
          </CardHeader>
          <CardContent>
            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={studyTrendData} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                  <defs>
                    <linearGradient id="colorHours2" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" className="stroke-slate-200 dark:stroke-slate-800" />
                  <XAxis dataKey="day" className="text-xs fill-slate-500 dark:fill-slate-400" tickLine={false} axisLine={false} />
                  <YAxis className="text-xs fill-slate-500 dark:fill-slate-400" tickLine={false} axisLine={false} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "rgb(15 23 42)",
                      border: "1px solid rgb(30 41 59)",
                      borderRadius: "0.75rem",
                      color: "rgb(241 245 249)",
                      fontSize: "0.875rem",
                    }}
                    itemStyle={{ color: "rgb(241 245 249)" }}
                  />
                  <Area type="monotone" dataKey="hours" stroke="#3b82f6" strokeWidth={2.5} fillOpacity={1} fill="url(#colorHours2)" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Learning Activity Mix</CardTitle>
            <CardDescription>Distribution of activity type</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="h-56 w-full">
              {hasActivityMix ? (
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie data={distributionData} cx="50%" cy="50%" innerRadius={50} outerRadius={80} paddingAngle={4} dataKey="value">
                      {distributionData.map((entry, idx) => (
                        <Cell key={idx} fill={entry.color} />
                      ))}
                    </Pie>
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "rgb(15 23 42)",
                        border: "1px solid rgb(30 41 59)",
                        borderRadius: "0.75rem",
                        color: "rgb(241 245 249)",
                        fontSize: "0.875rem",
                      }}
                      itemStyle={{ color: "rgb(241 245 249)" }}
                    />
                  </PieChart>
                </ResponsiveContainer>
              ) : (
                <div className="flex h-full items-center justify-center text-sm text-slate-400">No activity recorded yet</div>
              )}
            </div>
            <ul className="mt-4 grid grid-cols-2 gap-2 text-xs">
              {distributionData.map((d) => (
                <li key={d.name} className="flex items-center gap-2">
                  <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: d.color }} />
                  <span className="text-slate-600 dark:text-slate-400">{d.name}</span>
                  <span className="ml-auto font-medium text-slate-900 dark:text-slate-100">{d.value}</span>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <div className="flex items-center justify-between">
              <div>
                <CardTitle>Quiz Performance Over Time</CardTitle>
                <CardDescription>Verified scores across completed quizzes</CardDescription>
              </div>
              {quizImprovement !== null && (
                <span className="chip bg-accent-50 text-accent-700 dark:bg-accent-950/40 dark:text-accent-400">
                  <TrendingUp className="h-3 w-3" /> {quizImprovement >= 0 ? `+${quizImprovement}%` : `${quizImprovement}%`} change
                </span>
              )}
            </div>
          </CardHeader>
          <CardContent>
            <div className="h-72 w-full">
              {quizHistory.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={quizHistory} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" className="stroke-slate-200 dark:stroke-slate-800" />
                    <XAxis dataKey="week" className="text-xs fill-slate-500 dark:fill-slate-400" tickLine={false} axisLine={false} />
                    <YAxis domain={[0, 100]} className="text-xs fill-slate-500 dark:fill-slate-400" tickLine={false} axisLine={false} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "rgb(15 23 42)",
                        border: "1px solid rgb(30 41 59)",
                        borderRadius: "0.75rem",
                        color: "rgb(241 245 249)",
                        fontSize: "0.875rem",
                      }}
                      itemStyle={{ color: "rgb(241 245 249)" }}
                    />
                    <Line
                      type="monotone"
                      dataKey="score"
                      stroke="#22c55e"
                      strokeWidth={3}
                      dot={{ r: 4, fill: "#22c55e", strokeWidth: 2, stroke: "#fff" }}
                      activeDot={{ r: 6 }}
                    />
                  </LineChart>
                </ResponsiveContainer>
              ) : (
                <div className="flex h-full flex-col items-center justify-center gap-2 text-sm text-slate-400">
                  <p>No completed quizzes in this range yet.</p>
                  <Button size="sm" variant="outline" onClick={() => navigate(ROUTES.quiz)}>Take a Quiz</Button>
                </div>
              )}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Top Subjects</CardTitle>
            <CardDescription>Ranked by real quiz mastery score</CardDescription>
          </CardHeader>
          <CardContent>
            {subjectScores.length > 0 ? (
              <ul className="space-y-4">
                {[...subjectScores]
                  .sort((a, b) => b.score - a.score)
                  .slice(0, 6)
                  .map((s) => (
                    <li key={s.subject}>
                      <div className="flex items-center justify-between mb-1.5">
                        <div className="flex items-center gap-2">
                          <div className="flex h-8 w-8 items-center justify-center rounded-lg text-white" style={{ backgroundColor: s.color }}>
                            <BookOpen className="h-4 w-4" />
                          </div>
                          <span className="text-sm font-medium text-slate-900 dark:text-slate-100">{s.subject}</span>
                        </div>
                        <span className="text-sm font-bold text-slate-900 dark:text-slate-100">
                          {s.hasQuizData ? `${s.score}%` : "No quizzes"}
                        </span>
                      </div>
                      <Progress value={s.score} color="primary" size="sm" />
                    </li>
                  ))}
              </ul>
            ) : (
              <div className="py-12 text-center text-sm text-slate-400">Add subjects or take quizzes to track mastery</div>
            )}
          </CardContent>
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Subject Performance Comparison</CardTitle>
            <CardDescription>Average quiz mastery across subjects</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="h-72 w-full">
              {subjectScores.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={subjectScores} margin={{ top: 10, right: 10, left: -20, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" className="stroke-slate-200 dark:stroke-slate-800" />
                    <XAxis dataKey="subject" className="text-xs fill-slate-500 dark:fill-slate-400" tickLine={false} axisLine={false} />
                    <YAxis domain={[0, 100]} className="text-xs fill-slate-500 dark:fill-slate-400" tickLine={false} axisLine={false} />
                    <Tooltip
                      contentStyle={{
                        backgroundColor: "rgb(15 23 42)",
                        border: "1px solid rgb(30 41 59)",
                        borderRadius: "0.75rem",
                        color: "rgb(241 245 249)",
                        fontSize: "0.875rem",
                      }}
                      itemStyle={{ color: "rgb(241 245 249)" }}
                    />
                    <Bar dataKey="score" radius={[6, 6, 0, 0]}>
                      {subjectScores.map((entry, idx) => (
                        <Cell key={idx} fill={entry.color} />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              ) : (
                <div className="flex h-full items-center justify-center text-sm text-slate-400">No subject data available</div>
              )}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Learning Stats Overview</CardTitle>
            <CardDescription>Key verified metrics across all modules</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="space-y-5">
              <li className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary-50 text-primary-600 dark:bg-primary-950/40 dark:text-primary-400">
                    <MessageSquare className="h-5 w-5" />
                  </div>
                  <div>
                    <p className="text-sm font-medium text-slate-900 dark:text-slate-100">AI Messages Exchanged</p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">Total tutor conversation turns</p>
                  </div>
                </div>
                <span className="text-lg font-bold text-slate-900 dark:text-slate-100">{totalMessages}</span>
              </li>
              <li className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent-50 text-accent-600 dark:bg-accent-950/40 dark:text-accent-400">
                    <Layers className="h-5 w-5" />
                  </div>
                  <div>
                    <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Flashcard Mastery & Reviews</p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      {masteredFlashcards} mastered · {totalFlashcardReviews} total reviews
                    </p>
                  </div>
                </div>
                <span className="text-lg font-bold text-slate-900 dark:text-slate-100">{totalFlashcards}</span>
              </li>
              <li className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-secondary-50 text-secondary-600 dark:bg-secondary-950/40 dark:text-secondary-400">
                    <Trophy className="h-5 w-5" />
                  </div>
                  <div>
                    <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Average Quiz Score</p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">Cumulative server-graded performance</p>
                  </div>
                </div>
                <span className="text-lg font-bold text-slate-900 dark:text-slate-100">{quizAverage}%</span>
              </li>
              <li className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-warning-50 text-warning-600 dark:bg-warning-950/40 dark:text-warning-400">
                    <Activity className="h-5 w-5" />
                  </div>
                  <div>
                    <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Planner Tasks Completed</p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">Scheduled study milestones</p>
                  </div>
                </div>
                <span className="text-lg font-bold text-slate-900 dark:text-slate-100">
                  {completedTasks} / {totalTasks}
                </span>
              </li>
            </ul>
          </CardContent>
        </Card>
      </div>
    </motion.div>
  );
};
export default AnalyticsPage;
