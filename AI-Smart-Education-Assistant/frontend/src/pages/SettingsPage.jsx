import React, { useEffect, useState } from "react";
import { motion } from "framer-motion";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { useNavigate } from "react-router-dom";
import {
  Save,
  Moon,
  Bell,
  Globe,
  Database,
  Volume2,
  Mic,
  Palette,
  Eye,
  KeyRound,
} from "lucide-react";
import { useTheme } from "@/contexts/ThemeContext";
import { useAuth } from "@/contexts/AuthContext";
import {
  analyticsService,
  documentService,
  settingsService,
  userService,
} from "@/services";
import {
  Card,
  CardHeader,
  CardTitle,
  CardDescription,
  CardContent,
} from "@/components/ui/Card";
import { Button } from "@/components/ui/Button";
import { changePasswordSchema } from "@/utils/validation";
import { toast } from "@/components/ui/Toast";
import { Input } from "@/components/ui/Form";
import { APP_NAME, SUBJECTS } from "@/constants";
import { cn, formatFileSize } from "@/utils/format";

const SettingSection = ({ icon: Icon, title, description, children }) => (
  <Card>
    <CardHeader>
      <div className="flex items-start gap-3">
        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary-50 text-primary-600 dark:bg-primary-950/40 dark:text-primary-400">
          <Icon className="h-5 w-5" />
        </div>
        <div className="min-w-0">
          <CardTitle>{title}</CardTitle>
          <CardDescription>{description}</CardDescription>
        </div>
      </div>
    </CardHeader>
    <CardContent>{children}</CardContent>
  </Card>
);

const ToggleRow = ({ title, description, checked, onChange }) => (
  <li className="flex items-center justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors">
    <div className="min-w-0 pr-4">
      <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
        {title}
      </p>
      {description && (
        <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
          {description}
        </p>
      )}
    </div>
    <label className="relative inline-flex items-center cursor-pointer shrink-0">
      <input
        type="checkbox"
        checked={Boolean(checked)}
        onChange={(e) => onChange?.(e.target.checked)}
        className="sr-only peer"
      />
      <div className="w-11 h-6 bg-slate-200 peer-focus:outline-none rounded-full peer dark:bg-slate-700 peer-checked:after:translate-x-full peer-checked:after:border-white after:content-[''] after:absolute after:top-[2px] after:left-[2px] after:bg-white after:border-slate-300 after:border after:rounded-full after:h-5 after:w-5 after:transition-all dark:border-slate-600 peer-checked:bg-primary-600" />
    </label>
  </li>
);

export const SettingsPage = () => {
  const navigate = useNavigate();
  const { theme, setTheme } = useTheme();
  const { user, logout } = useAuth();
  const [storageBytes, setStorageBytes] = useState(0);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [prefs, setPrefs] = useState({
    compact_mode: false,
    reduce_animations: false,
    study_reminders: true,
    ai_suggestions: true,
    quiz_results: true,
    flashcard_reviews: true,
    marketing_emails: false,
    voice_input: true,
    ai_voice_responses: false,
    voice_speed: "Normal",
    response_detail_level: "Balanced",
    always_include_citations: true,
    use_simplified_language: false,
    adaptive_difficulty: true,
    preferred_subjects: SUBJECTS.slice(0, 3),
    two_factor_enabled: false,
    active_session_logs: true,
  });

  useEffect(() => {
    let active = true;
    settingsService.get()
      .then((res) => {
        if (!active || !res?.data) return;
        setPrefs((prev) => ({ ...prev, ...res.data }));
      })
      .catch(() => {});

    documentService.list()
      .then((res) => {
        if (!active || !Array.isArray(res?.data)) return;
        const total = res.data.reduce((sum, d) => sum + (Number(d.file_size) || 0), 0);
        setStorageBytes(total);
      })
      .catch(() => {});

    return () => {
      active = false;
    };
  }, []);

  const updatePref = async (patch) => {
    setPrefs((prev) => ({ ...prev, ...patch }));
    try {
      await settingsService.update(patch);
      toast.success("Settings saved");
    } catch {
      toast.error("Failed to save settings");
    }
  };

  const {
    register,
    handleSubmit,
    formState: { errors, isSubmitting },
    reset,
  } = useForm({
    resolver: zodResolver(changePasswordSchema),
    defaultValues: {
      currentPassword: "",
      newPassword: "",
      confirmPassword: "",
    },
  });

  const onSubmit = async (data) => {
    try {
      await userService.changePassword(
        data.currentPassword,
        data.newPassword,
        data.confirmPassword,
      );
      toast.success("Password changed successfully");
      reset();
    } catch (error) {
      const message =
        error instanceof Error ? error.message : "Failed to change password";
      toast.error(message);
    }
  };

  const handleExportData = async () => {
    try {
      const [overviewRes, docsRes] = await Promise.allSettled([
        analyticsService.getOverview(),
        documentService.list(),
      ]);
      const payload = {
        exported_at: new Date().toISOString(),
        user,
        settings: prefs,
        analytics: overviewRes.status === "fulfilled" ? overviewRes.value?.data : null,
        documents: docsRes.status === "fulfilled" ? docsRes.value?.data : [],
      };
      const blob = new Blob([JSON.stringify(payload, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `learnflow-export-${new Date().toISOString().slice(0, 10)}.json`;
      a.click();
      URL.revokeObjectURL(url);
      toast.success("Data exported");
    } catch {
      toast.error("Failed to export data");
    }
  };

  const handleDeleteAccount = async () => {
    if (!confirmDelete) {
      setConfirmDelete(true);
      return;
    }
    try {
      await userService.deleteAccount();
      await logout();
      toast.success("Account deleted");
      navigate("/login", { replace: true });
    } catch (error) {
      toast.error(error?.message || "Failed to delete account");
    }
  };

  const maxQuotaBytes = 2 * 1024 * 1024 * 1024;
  const storagePct = Math.min(100, (storageBytes / maxQuotaBytes) * 100);

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-6"
    >
      <div>
        <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100">
          Settings
        </h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Configure preferences, customize the app, and manage your account
        </p>
      </div>

      <SettingSection
        icon={Palette}
        title="Appearance"
        description={`Customize how ${APP_NAME} looks and feels for you`}
      >
        <ul className="space-y-3">
          <li className="flex items-center justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors">
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                <Moon className="h-4 w-4" />
              </div>
              <div>
                <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                  Theme
                </p>
                <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                  Switch between light and dark mode
                </p>
              </div>
            </div>
            <div className="flex rounded-lg border border-slate-200 dark:border-slate-700 p-0.5 bg-slate-100 dark:bg-slate-800">
              {["light", "dark"].map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => {
                    setTheme(t);
                    updatePref({ theme: t });
                  }}
                  className={cn(
                    "px-3 py-1.5 text-xs font-medium rounded-md capitalize transition-all",
                    theme === t
                      ? "bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100 shadow-sm"
                      : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100",
                  )}
                >
                  {t}
                </button>
              ))}
            </div>
          </li>
          <ToggleRow
            title="Compact Mode"
            description="Reduce spacing and increase information density"
            checked={prefs.compact_mode}
            onChange={(val) => updatePref({ compact_mode: val })}
          />
          <ToggleRow
            title="Reduce Animations"
            description="Minimize motion effects for accessibility"
            checked={prefs.reduce_animations}
            onChange={(val) => updatePref({ reduce_animations: val })}
          />
        </ul>
      </SettingSection>

      <SettingSection
        icon={Bell}
        title="Notifications"
        description="Choose what updates you want to receive"
      >
        <ul className="space-y-3">
          <ToggleRow
            title="Study Reminders"
            description="Get reminders for your scheduled study sessions"
            checked={prefs.study_reminders}
            onChange={(val) => updatePref({ study_reminders: val })}
          />
          <ToggleRow
            title="AI Suggestions"
            description="Weekly personalized study recommendations"
            checked={prefs.ai_suggestions}
            onChange={(val) => updatePref({ ai_suggestions: val })}
          />
          <ToggleRow
            title="Quiz Results"
            description="Notify when a new quiz has been graded"
            checked={prefs.quiz_results}
            onChange={(val) => updatePref({ quiz_results: val })}
          />
          <ToggleRow
            title="Flashcard Reviews"
            description="Daily reminder to review due flashcards"
            checked={prefs.flashcard_reviews}
            onChange={(val) => updatePref({ flashcard_reviews: val })}
          />
          <ToggleRow
            title="Marketing"
            description="Occasional product updates and news"
            checked={prefs.marketing_emails}
            onChange={(val) => updatePref({ marketing_emails: val })}
          />
        </ul>
      </SettingSection>

      <SettingSection
        icon={Mic}
        title="Voice & Audio"
        description="Settings for voice interaction and audio feedback"
      >
        <ul className="space-y-3">
          <ToggleRow
            title="Voice Input"
            description="Enable microphone for voice questions"
            checked={prefs.voice_input}
            onChange={(val) => updatePref({ voice_input: val })}
          />
          <ToggleRow
            title="AI Voice Responses"
            description="Have responses read aloud"
            checked={prefs.ai_voice_responses}
            onChange={(val) => updatePref({ ai_voice_responses: val })}
          />
          <li className="flex items-center justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors">
            <div className="flex items-center gap-3">
              <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                <Volume2 className="h-4 w-4" />
              </div>
              <div>
                <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                  Voice Speed
                </p>
                <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                  Playback speed for AI responses
                </p>
              </div>
            </div>
            <select
              className="input-base w-32 h-9 text-xs"
              value={prefs.voice_speed}
              onChange={(e) => updatePref({ voice_speed: e.target.value })}
            >
              <option value="Slow">Slow</option>
              <option value="Normal">Normal</option>
              <option value="Fast">Fast</option>
            </select>
          </li>
        </ul>
      </SettingSection>

      <SettingSection
        icon={Eye}
        title="AI Behavior"
        description="Customize how the AI assistant responds"
      >
        <ul className="space-y-3">
          <li className="flex items-center justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors">
            <div>
              <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                Response Detail Level
              </p>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                How comprehensive answers should be
              </p>
            </div>
            <select
              className="input-base w-40 h-9 text-xs"
              value={prefs.response_detail_level}
              onChange={(e) => updatePref({ response_detail_level: e.target.value })}
            >
              <option value="Concise">Concise</option>
              <option value="Balanced">Balanced</option>
              <option value="Detailed">Detailed</option>
            </select>
          </li>
          <ToggleRow
            title="Always Include Citations"
            description="Show source references for every answer"
            checked={prefs.always_include_citations}
            onChange={(val) => updatePref({ always_include_citations: val })}
          />
          <ToggleRow
            title="Use Simplified Language"
            description="Prefer simpler explanations when possible"
            checked={prefs.use_simplified_language}
            onChange={(val) => updatePref({ use_simplified_language: val })}
          />
          <ToggleRow
            title="Adaptive Difficulty"
            description="Match responses to your understanding level"
            checked={prefs.adaptive_difficulty}
            onChange={(val) => updatePref({ adaptive_difficulty: val })}
          />
        </ul>
      </SettingSection>

      <SettingSection
        icon={Globe}
        title="Regional Preferences"
        description="Language and region settings"
      >
        <ul className="space-y-3">
          <li className="flex items-center justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors">
            <div>
              <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                Preferred Subjects
              </p>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Shown first throughout the app
              </p>
            </div>
            <select
              className="input-base w-44 h-24 text-xs"
              multiple
              value={prefs.preferred_subjects}
              onChange={(e) => {
                const selected = Array.from(e.target.selectedOptions).map((o) => o.value);
                updatePref({ preferred_subjects: selected });
              }}
            >
              {SUBJECTS.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </li>
        </ul>
      </SettingSection>

      <SettingSection
        icon={KeyRound}
        title="Security"
        description="Protect your account and data"
      >
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-1">
            <Input
              label="Current Password"
              id="currentPassword"
              type="password"
              autoComplete="current-password"
              placeholder="••••••••"
              error={errors.currentPassword?.message}
              {...register("currentPassword")}
            />

            <Input
              label="New Password"
              id="newPassword"
              type="password"
              autoComplete="new-password"
              placeholder="Create a strong password"
              helperText="Use 8+ chars with uppercase, lowercase, numbers, and symbol"
              error={errors.newPassword?.message}
              {...register("newPassword")}
            />

            <Input
              label="Confirm New Password"
              id="confirmPassword"
              type="password"
              autoComplete="new-password"
              placeholder="Retype your new password"
              error={errors.confirmPassword?.message}
              {...register("confirmPassword")}
            />
          </div>
          <div className="pt-2 flex flex-wrap gap-3">
            <Button
              type="submit"
              variant="primary"
              loading={isSubmitting}
              leftIcon={<Save className="h-4 w-4" />}
            >
              Update Password
            </Button>
          </div>
        </form>

        <div className="mt-6 pt-6 border-t border-slate-200 dark:border-slate-800">
          <ul className="space-y-3">
            <ToggleRow
              title="Two-Factor Authentication"
              description="Add an extra layer of security"
              checked={prefs.two_factor_enabled}
              onChange={(val) => updatePref({ two_factor_enabled: val })}
            />
            <ToggleRow
              title="Active Session Logs"
              description="Stay notified of new logins"
              checked={prefs.active_session_logs}
              onChange={(val) => updatePref({ active_session_logs: val })}
            />
          </ul>
        </div>
      </SettingSection>

      <SettingSection
        icon={Database}
        title="Data & Storage"
        description="Manage your stored data and preferences"
      >
        <ul className="space-y-3">
          <li className="flex items-center justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors">
            <div>
              <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                Storage Used
              </p>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                {formatFileSize(storageBytes)} of 2 GB ({storagePct.toFixed(2)}%)
              </p>
            </div>
            <div className="w-40">
              <div className="h-2 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                <div
                  className="h-full rounded-full bg-primary-600"
                  style={{ width: `${Math.max(1, storagePct)}%` }}
                />
              </div>
            </div>
          </li>
          <li className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors">
            <div>
              <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                Export Your Data
              </p>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Download all your stored data as JSON
              </p>
            </div>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={handleExportData}>
                Export
              </Button>
            </div>
          </li>
          <li className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-danger-200 dark:border-danger-900 bg-danger-50/40 dark:bg-danger-950/20 p-4">
            <div>
              <p className="text-sm font-medium text-danger-700 dark:text-danger-400">
                Delete My Account
              </p>
              <p className="mt-0.5 text-xs text-danger-600/80 dark:text-danger-400/80">
                Permanently deactivate your account and clear local sessions.
              </p>
            </div>
            <div className="flex gap-2">
              {confirmDelete && (
                <Button variant="ghost" size="sm" onClick={() => setConfirmDelete(false)}>
                  Cancel
                </Button>
              )}
              <Button variant="danger" size="sm" onClick={handleDeleteAccount}>
                {confirmDelete ? "Confirm Delete" : "Delete Account"}
              </Button>
            </div>
          </li>
        </ul>
      </SettingSection>
    </motion.div>
  );
};
