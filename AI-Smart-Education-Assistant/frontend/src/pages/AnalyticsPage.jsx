import React, { useEffect, useMemo, useState } from "react";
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
} from "lucide-react";
import { Button } from "@/components/ui/Button";
import { Progress } from "@/components/ui/Progress";
import { ROUTES, SUBJECT_COLORS } from "@/constants";
import { useNavigate } from "react-router-dom";
import {
  analyticsService,
  quizService,
  subjectService,
  plannerService,
} from "@/services";
import { toast } from "@/components/ui/Toast";

const DAY_NAMES = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];

const unwrap = (res) => res?.data?.data ?? res?.data ?? res;

export const AnalyticsPage = () => {
  const navigate = useNavigate();
  const [timeframe, setTimeframe] = useState("Week");
  const [showCustomRange, setShowCustomRange] = useState(false);
  const [customStart, setCustomStart] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() - 30);
    return d.toISOString().split("T")[0];
  });
  const [customEnd, setCustomEnd] = useState(
    () => new Date().toISOString().split("T")[0],
  );
  const [loading, setLoading] = useState(true);
  const [overview, setOverview] = useState(null);
  const [quizzes, setQuizzes] = useState([]);
  const [subjects, setSubjects] = useState([]);
  const [tasks, setTasks] = useState([]);

  useEffect(() => {
    let active = true;
    const loadAnalytics = async () => {
      setLoading(true);
      try {
        const [ovRes, qRes, sRes, tRes] = await Promise.allSettled([
          analyticsService.getOverview(),
          quizService.list(),
          subjectService.list(),
          plannerService.list(),
        ]);
        if (!active) return;

        if (ovRes.status === "fulfilled") {
          setOverview(unwrap(ovRes.value) || null);
        }
        if (qRes.status === "fulfilled") {
          const data = unwrap(qRes.value);
          setQuizzes(Array.isArray(data) ? data : []);
        }
        if (sRes.status === "fulfilled") {
          const data = unwrap(sRes.value);
          setSubjects(Array.isArray(data) ? data : []);
        }
        if (tRes.status === "fulfilled") {
          const data = unwrap(tRes.value);
          setTasks(Array.isArray(data) ? data : []);
        }
      } catch (err) {
        if (active) {
          toast.error("Failed to load analytics data");
        }
      } finally {
        if (active) setLoading(false);
      }
    };
    loadAnalytics();
    return () => {
      active = false;
    };
  }, []);

  const rangeBounds = useMemo(() => {
    const now = new Date();
    const end = new Date(now);
    end.setHours(23, 59, 59, 999);
    const start = new Date(now);
    if (timeframe === "Custom" && customStart && customEnd) {
      const s = new Date(customStart);
      const e = new Date(customEnd);
      e.setHours(23, 59, 59, 999);
      return { start: s, end: e };
    }
    if (timeframe === "Week") start.setDate(start.getDate() - 7);
    else if (timeframe === "Month") start.setDate(start.getDate() - 30);
    else start.setDate(start.getDate() - 365);
    start.setHours(0, 0, 0, 0);
    return { start, end };
  }, [timeframe, customStart, customEnd]);

  const inRange = useMemo(() => {
    return (dateStr) => {
      if (!dateStr) return true;
      const d = new Date(dateStr);
      if (Number.isNaN(d.getTime())) return true;
      return d >= rangeBounds.start && d <= rangeBounds.end;
    };
  }, [rangeBounds]);

  const filteredQuizzes = useMemo(
    () =>
      quizzes.filter((q) =>
        inRange(q.created_at || q.updated_at || q.created_date),
      ),
    [quizzes, inRange],
  );

  const filteredTasks = useMemo(
    () =>
      tasks.filter((t) =>
        inRange(t.task_date || t.created_at || t.updated_at),
      ),
    [tasks, inRange],
  );

  const studyTrendData = useMemo(() => {
    if (timeframe === "Year") {
      const buckets = Array.from({ length: 12 }, (_, idx) => {
        const d = new Date();
        d.setMonth(d.getMonth() - (11 - idx));
        return {
          key: `${d.getFullYear()}-${d.getMonth()}`,
          day: d.toLocaleDateString(undefined, { month: "short" }),
          hours: 0,
          quizzes: 0,
        };
      });
      filteredTasks.forEach((t) => {
        const d = new Date(t.task_date || t.created_at);
        const key = `${d.getFullYear()}-${d.getMonth()}`;
        const bucket = buckets.find((b) => b.key === key);
        if (bucket && (t.completed || t.status === "completed")) {
          bucket.hours += (Number(t.duration_minutes) || 45) / 60;
        }
      });
      filteredQuizzes.forEach((q) => {
        const d = new Date(q.created_at || Date.now());
        const key = `${d.getFullYear()}-${d.getMonth()}`;
        const bucket = buckets.find((b) => b.key === key);
        if (bucket) {
          bucket.quizzes += 1;
          bucket.hours += 0.5;
        }
      });
      return buckets.map((b) => ({
        ...b,
        hours: Number(b.hours.toFixed(1)),
      }));
    }

    const numDays = timeframe === "Month" ? 30 : 7;
    const buckets = Array.from({ length: numDays }, (_, idx) => {
      const d = new Date();
      d.setDate(d.getDate() - (numDays - 1 - idx));
      const iso = d.toISOString().split("T")[0];
      return {
        key: iso,
        day:
          numDays <= 7
            ? DAY_NAMES[d.getDay()]
            : `${d.getMonth() + 1}/${d.getDate()}`,
        hours: 0,
        quizzes: 0,
      };
    });

    filteredTasks.forEach((t) => {
      const iso = String(t.task_date || t.created_at || "").split("T")[0];
      const bucket = buckets.find((b) => b.key === iso);
      if (bucket && (t.completed || t.status === "completed")) {
        bucket.hours += (Number(t.duration_minutes) || 45) / 60;
      }
    });
    filteredQuizzes.forEach((q) => {
      const iso = String(q.created_at || "").split("T")[0];
      const bucket = buckets.find((b) => b.key === iso);
      if (bucket) {
        bucket.quizzes += 1;
        bucket.hours += 0.5;
      }
    });

    return buckets.map((b) => ({
      ...b,
      hours: Number(b.hours.toFixed(1)),
    }));
  }, [timeframe, filteredTasks, filteredQuizzes]);

  const distributionData = useMemo(
    () => [
      {
        name: "Chats",
        value: Number(overview?.total_chats || 0),
        color: "#3b82f6",
      },
      {
        name: "Quizzes",
        value: Number(overview?.total_quizzes || quizzes.length || 0),
        color: "#a855f7",
      },
      {
        name: "Flashcards",
        value: Number(overview?.total_flashcards || 0),
        color: "#22c55e",
      },
      {
        name: "Documents",
        value: Number(overview?.total_documents || 0),
        color: "#f97316",
      },
    ],
    [overview, quizzes.length],
  );

  const quizHistory = useMemo(() => {
    const recent =
      overview?.recent_quizzes && overview.recent_quizzes.length > 0
        ? overview.recent_quizzes
        : filteredQuizzes;

    return recent
      .slice()
      .reverse()
      .map((q, idx) => ({
        week: q.title ? q.title.slice(0, 12) : `Quiz ${idx + 1}`,
        score: Math.round(
          Number(q.score ?? q.percentage ?? q.quiz_score ?? 0),
        ),
      }));
  }, [overview, filteredQuizzes]);

  const quizImprovement = useMemo(() => {
    if (quizHistory.length < 2) return null;
    const first = quizHistory[0].score;
    const last = quizHistory[quizHistory.length - 1].score;
    return Math.round(last - first);
  }, [quizHistory]);

  const subjectScores = useMemo(() => {
    const scoreBySubject = {};
    filteredQuizzes.forEach((q) => {
      const subName = q.subject || q.topic || "General";
      const val = Number(q.score ?? q.percentage);
      if (!Number.isNaN(val)) {
        if (!scoreBySubject[subName]) scoreBySubject[subName] = [];
        scoreBySubject[subName].push(val);
      }
    });

    const sourceSubjects =
      subjects.length > 0
        ? subjects
        : Array.isArray(overview?.subjects)
          ? overview.subjects
          : [];

    if (sourceSubjects.length > 0) {
      return sourceSubjects.slice(0, 8).map((s, idx) => {
        const name = s.subject_name || s.name || `Subject ${idx + 1}`;
        const scores = scoreBySubject[name] || [];
        const avg =
          scores.length > 0
            ? Math.round(scores.reduce((a, b) => a + b, 0) / scores.length)
            : Math.min(
                100,
                Math.round(Number(s.mastery_score ?? s.progress ?? 0)) ||
                  (s.document_count ? Math.min(100, s.document_count * 15) : 0),
              );
        return {
          subject: name,
          score: avg,
          color: s.color || SUBJECT_COLORS[idx % SUBJECT_COLORS.length],
        };
      });
    }

    return Object.entries(scoreBySubject).map(([name, scores], idx) => ({
      subject: name,
      score: Math.round(scores.reduce((a, b) => a + b, 0) / scores.length),
      color: SUBJECT_COLORS[idx % SUBJECT_COLORS.length],
    }));
  }, [subjects, overview, filteredQuizzes]);

  const totalStudyHours = Number(overview?.total_study_hours || 0).toFixed(1);
  const totalDocuments = Number(overview?.total_documents || 0);
  const totalSubjects = Number(overview?.total_subjects || subjects.length || 0);
  const totalQuizzes = Number(overview?.total_quizzes || quizzes.length || 0);
  const quizAverage = Math.round(Number(overview?.quiz_average || 0));
  const learningStreak = Number(overview?.learning_streak || 0);
  const totalMessages = Number(overview?.total_messages || 0);
  const totalFlashcards = Number(overview?.total_flashcards || 0);
  const completedTasks = Number(overview?.completed_tasks || 0);
  const totalTasks = Number(overview?.total_tasks || 0);
  const hasActivityMix = distributionData.some((d) => d.value > 0);

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-6"
    >
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100">
            Analytics
          </h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Track your learning progress, performance, and growth over time
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-lg border border-slate-200 dark:border-slate-700 p-0.5 bg-slate-100 dark:bg-slate-800">
            {["Week", "Month", "Year"].map((f) => (
              <button
                key={f}
                type="button"
                onClick={() => {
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
              <label className="block text-xs font-medium text-slate-500 mb-1">
                From
              </label>
              <input
                type="date"
                value={customStart}
                onChange={(e) => {
                  setCustomStart(e.target.value);
                  setTimeframe("Custom");
                }}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">
                To
              </label>
              <input
                type="date"
                value={customEnd}
                onChange={(e) => {
                  setCustomEnd(e.target.value);
                  setTimeframe("Custom");
                }}
                className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
            <Button
              size="sm"
              onClick={() => {
                setTimeframe("Custom");
                setShowCustomRange(false);
              }}
            >
              Apply
            </Button>
          </div>
        </Card>
      )}

      <div className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          title="Total Study Hours"
          value={loading ? "..." : `${totalStudyHours}h`}
          description="lifetime learning"
          icon={<Clock className="h-6 w-6" />}
          color="primary"
        />

        <StatCard
          title="Documents Processed"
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
          description={learningStreak > 0 ? "keep it up!" : "start studying today"}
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
                <CardDescription>
                  Hours studied ({timeframe.toLowerCase()})
                </CardDescription>
              </div>
              <Button
                variant="ghost"
                size="sm"
                rightIcon={<ChevronRight className="h-4 w-4" />}
                onClick={() => navigate(ROUTES.dashboard)}
              >
                Details
              </Button>
            </div>
          </CardHeader>
          <CardContent>
            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart
                  data={studyTrendData}
                  margin={{ top: 10, right: 10, left: -20, bottom: 0 }}
                >
                  <defs>
                    <linearGradient
                      id="colorHours2"
                      x1="0"
                      y1="0"
                      x2="0"
                      y2="1"
                    >
                      <stop offset="5%" stopColor="#3b82f6" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="#3b82f6" stopOpacity={0} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid
                    strokeDasharray="3 3"
                    className="stroke-slate-200 dark:stroke-slate-800"
                  />
                  <XAxis
                    dataKey="day"
                    className="text-xs fill-slate-500 dark:fill-slate-400"
                    tickLine={false}
                    axisLine={false}
                  />
                  <YAxis
                    className="text-xs fill-slate-500 dark:fill-slate-400"
                    tickLine={false}
                    axisLine={false}
                  />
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

                  <Area
                    type="monotone"
                    dataKey="hours"
                    stroke="#3b82f6"
                    strokeWidth={2.5}
                    fillOpacity={1}
                    fill="url(#colorHours2)"
                  />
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
                    <Pie
                      data={distributionData}
                      cx="50%"
                      cy="50%"
                      innerRadius={50}
                      outerRadius={80}
                      paddingAngle={4}
                      dataKey="value"
                    >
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
                <div className="flex h-full items-center justify-center text-sm text-slate-400">
                  No activity recorded yet
                </div>
              )}
            </div>
            <ul className="mt-4 grid grid-cols-2 gap-2 text-xs">
              {distributionData.map((d) => (
                <li key={d.name} className="flex items-center gap-2">
                  <span
                    className="h-2.5 w-2.5 rounded-full"
                    style={{ backgroundColor: d.color }}
                  />
                  <span className="text-slate-600 dark:text-slate-400">
                    {d.name}
                  </span>
                  <span className="ml-auto font-medium text-slate-900 dark:text-slate-100">
                    {d.value}
                  </span>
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
                <CardDescription>Scores across completed quizzes</CardDescription>
              </div>
              {quizImprovement !== null && (
                <span className="chip bg-accent-50 text-accent-700 dark:bg-accent-950/40 dark:text-accent-400">
                  <TrendingUp className="h-3 w-3" />{" "}
                  {quizImprovement >= 0 ? `+${quizImprovement}%` : `${quizImprovement}%`}{" "}
                  change
                </span>
              )}
            </div>
          </CardHeader>
          <CardContent>
            <div className="h-72 w-full">
              {quizHistory.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart
                    data={quizHistory}
                    margin={{ top: 10, right: 10, left: -20, bottom: 0 }}
                  >
                    <CartesianGrid
                      strokeDasharray="3 3"
                      className="stroke-slate-200 dark:stroke-slate-800"
                    />
                    <XAxis
                      dataKey="week"
                      className="text-xs fill-slate-500 dark:fill-slate-400"
                      tickLine={false}
                      axisLine={false}
                    />
                    <YAxis
                      domain={[0, 100]}
                      className="text-xs fill-slate-500 dark:fill-slate-400"
                      tickLine={false}
                      axisLine={false}
                    />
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
                      dot={{
                        r: 4,
                        fill: "#22c55e",
                        strokeWidth: 2,
                        stroke: "#fff",
                      }}
                      activeDot={{ r: 6 }}
                    />
                  </LineChart>
                </ResponsiveContainer>
              ) : (
                <div className="flex h-full flex-col items-center justify-center gap-2 text-sm text-slate-400">
                  <p>No completed quizzes in this range yet.</p>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => navigate(ROUTES.quiz)}
                  >
                    Take a Quiz
                  </Button>
                </div>
              )}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Top Subjects</CardTitle>
            <CardDescription>Ranked by mastery score</CardDescription>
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
                          <div
                            className="flex h-8 w-8 items-center justify-center rounded-lg text-white"
                            style={{ backgroundColor: s.color }}
                          >
                            <BookOpen className="h-4 w-4" />
                          </div>
                          <span className="text-sm font-medium text-slate-900 dark:text-slate-100">
                            {s.subject}
                          </span>
                        </div>
                        <span className="text-sm font-bold text-slate-900 dark:text-slate-100">
                          {s.score}%
                        </span>
                      </div>
                      <Progress value={s.score} color="primary" size="sm" />
                    </li>
                  ))}
              </ul>
            ) : (
              <div className="py-12 text-center text-sm text-slate-400">
                Add subjects or take quizzes to track mastery
              </div>
            )}
          </CardContent>
        </Card>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Subject Performance Comparison</CardTitle>
            <CardDescription>
              Average quiz scores & progress across subjects
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="h-72 w-full">
              {subjectScores.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={subjectScores}
                    margin={{ top: 10, right: 10, left: -20, bottom: 0 }}
                  >
                    <CartesianGrid
                      strokeDasharray="3 3"
                      className="stroke-slate-200 dark:stroke-slate-800"
                    />
                    <XAxis
                      dataKey="subject"
                      className="text-xs fill-slate-500 dark:fill-slate-400"
                      tickLine={false}
                      axisLine={false}
                    />
                    <YAxis
                      domain={[0, 100]}
                      className="text-xs fill-slate-500 dark:fill-slate-400"
                      tickLine={false}
                      axisLine={false}
                    />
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
                <div className="flex h-full items-center justify-center text-sm text-slate-400">
                  No subject data available
                </div>
              )}
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Learning Stats Overview</CardTitle>
            <CardDescription>Key metrics at a glance</CardDescription>
          </CardHeader>
          <CardContent>
            <ul className="space-y-5">
              <li className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-primary-50 text-primary-600 dark:bg-primary-950/40 dark:text-primary-400">
                    <MessageSquare className="h-5 w-5" />
                  </div>
                  <div>
                    <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                      AI Messages Exchanged
                    </p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Total tutor conversation turns
                    </p>
                  </div>
                </div>
                <span className="text-lg font-bold text-slate-900 dark:text-slate-100">
                  {totalMessages}
                </span>
              </li>
              <li className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent-50 text-accent-600 dark:bg-accent-950/40 dark:text-accent-400">
                    <Layers className="h-5 w-5" />
                  </div>
                  <div>
                    <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                      Flashcards Created
                    </p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Spaced repetition practice
                    </p>
                  </div>
                </div>
                <span className="text-lg font-bold text-slate-900 dark:text-slate-100">
                  {totalFlashcards}
                </span>
              </li>
              <li className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-secondary-50 text-secondary-600 dark:bg-secondary-950/40 dark:text-secondary-400">
                    <Trophy className="h-5 w-5" />
                  </div>
                  <div>
                    <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                      Average Quiz Score
                    </p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Cumulative quiz performance
                    </p>
                  </div>
                </div>
                <span className="text-lg font-bold text-slate-900 dark:text-slate-100">
                  {quizAverage}%
                </span>
              </li>
              <li className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-warning-50 text-warning-600 dark:bg-warning-950/40 dark:text-warning-400">
                    <Activity className="h-5 w-5" />
                  </div>
                  <div>
                    <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                      Planner Tasks Completed
                    </p>
                    <p className="text-xs text-slate-500 dark:text-slate-400">
                      Scheduled study milestones
                    </p>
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
