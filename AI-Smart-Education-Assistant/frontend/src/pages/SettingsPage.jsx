import React, { useEffect, useState, useCallback } from "react";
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
  ShieldCheck,
  Monitor,
  Trash2,
  Copy,
  X,
} from "lucide-react";
import { useTheme } from "@/contexts/ThemeContext";
import { useAuth } from "@/contexts/AuthContext";
import { useApp } from "@/contexts/AppContext";
import {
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
import { cn, formatFileSize, formatRelativeTime } from "@/utils/format";

const unwrap = (res) => res?.data?.data ?? res?.data ?? res;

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
      <p className="text-sm font-medium text-slate-900 dark:text-slate-100">{title}</p>
      {description && <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">{description}</p>}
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
  const { user, logout, refreshUser } = useAuth();
  const { applySettingsSnapshot, invalidateScope } = useApp();

  const [storageBytes, setStorageBytes] = useState(0);
  const [sessions, setSessions] = useState([]);
  const [exporting, setExporting] = useState(false);

  // 2FA setup/disable state
  const [twoFactorSetup, setTwoFactorSetup] = useState(null); // { secret, otpauth_uri }
  const [twoFactorCode, setTwoFactorCode] = useState("");
  const [backupCodes, setBackupCodes] = useState([]);
  const [disable2faModal, setDisable2faModal] = useState(false);
  const [disable2faPw, setDisable2faPw] = useState("");

  // Account deletion modal
  const [deleteModalOpen, setDeleteModalOpen] = useState(false);
  const [deletePassword, setDeletePassword] = useState("");
  const [deletingAccount, setDeletingAccount] = useState(false);

  const [prefs, setPrefs] = useState({
    compact_mode: false,
    reduce_animations: false,
    study_reminders: true,
    ai_suggestions: true,
    quiz_results: true,
    flashcard_reviews: true,
    marketing_emails: false,
    voice_input: true,
    ai_voice_responses: true,
    voice_speed: "Normal",
    response_detail_level: "Balanced",
    always_include_citations: true,
    use_simplified_language: false,
    adaptive_difficulty: true,
    language: "English",
    preferred_subjects: SUBJECTS.slice(0, 3),
    two_factor_enabled: Boolean(user?.totp_enabled),
    active_session_logs: true,
  });

  const loadSettingsAndSessions = useCallback(async () => {
    const [setRes, docsRes, sessRes] = await Promise.allSettled([
      settingsService.get(),
      documentService.list(),
      userService.listSessions(),
    ]);

    if (setRes.status === "fulfilled" && setRes.value?.data) {
      setPrefs((prev) => ({
        ...prev,
        ...setRes.value.data,
        two_factor_enabled: Boolean(user?.totp_enabled ?? setRes.value.data.two_factor_enabled),
      }));
    }
    if (docsRes.status === "fulfilled" && Array.isArray(docsRes.value?.data)) {
      const total = docsRes.value.data.reduce((sum, d) => sum + (Number(d.file_size) || 0), 0);
      setStorageBytes(total);
    }
    if (sessRes.status === "fulfilled") {
      const sList = unwrap(sessRes.value);
      setSessions(Array.isArray(sList) ? sList : []);
    }
  }, [user?.totp_enabled]);

  useEffect(() => {
    loadSettingsAndSessions();
  }, [loadSettingsAndSessions]);

  const updatePref = async (patch) => {
    const previous = { ...prefs };
    setPrefs((prev) => ({ ...prev, ...patch }));
    applySettingsSnapshot(patch);
    try {
      await settingsService.update(patch);
      invalidateScope("settings");
      toast.success("Settings saved");
    } catch (err) {
      setPrefs(previous);
      applySettingsSnapshot(previous);
      toast.error(err?.message || "Failed to save settings");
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
      await userService.changePassword(data.currentPassword, data.newPassword, data.confirmPassword);
      toast.success("Password updated. All active sessions signed out for your security.");
      reset();
      await logout();
      navigate("/login", { replace: true });
    } catch (error) {
      toast.error(error?.message || "Failed to change password");
    }
  };

  const handleStart2faSetup = async () => {
    try {
      const res = await userService.setupTwoFactor();
      setTwoFactorSetup(unwrap(res));
      setTwoFactorCode("");
      setBackupCodes([]);
    } catch (err) {
      toast.error(err?.message || "Failed to initialize 2FA setup");
    }
  };

  const handleVerifyEnable2fa = async (e) => {
    e.preventDefault();
    try {
      const res = await userService.enableTwoFactor(twoFactorCode.trim());
      const payload = unwrap(res);
      setBackupCodes(payload?.backup_codes || []);
      setPrefs((p) => ({ ...p, two_factor_enabled: true }));
      setTwoFactorSetup(null);
      await refreshUser();
      toast.success("Two-Factor Authentication enabled! Save your backup codes now.");
    } catch (err) {
      toast.error(err?.message || "Invalid verification code");
    }
  };

  const handleDisable2faSubmit = async (e) => {
    e.preventDefault();
    try {
      await userService.disableTwoFactor(disable2faPw);
      setPrefs((p) => ({ ...p, two_factor_enabled: false }));
      setDisable2faModal(false);
      setDisable2faPw("");
      await refreshUser();
      toast.success("Two-Factor Authentication disabled");
    } catch (err) {
      toast.error(err?.message || "Failed to disable 2FA");
    }
  };

  const handleRevokeSession = async (sessionId) => {
    try {
      await userService.revokeSession(sessionId);
      setSessions((prev) => prev.filter((s) => s.id !== sessionId));
      toast.success("Session revoked");
    } catch (err) {
      toast.error(err?.message || "Failed to revoke session");
    }
  };

  const handleExportData = async () => {
    setExporting(true);
    try {
      const blob = await userService.exportAllData();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `learnflow-export-${new Date().toISOString().slice(0, 10)}.json`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      toast.success("Complete GDPR data export downloaded");
    } catch {
      toast.error("Failed to export data");
    } finally {
      setExporting(false);
    }
  };

  const handleConfirmDeleteAccount = async (e) => {
    e.preventDefault();
    setDeletingAccount(true);
    try {
      await userService.deleteAccount(deletePassword);
      await logout();
      toast.success("Your account and all data have been permanently deleted.");
      navigate("/login", { replace: true });
    } catch (err) {
      toast.error(err?.message || "Failed to delete account");
    } finally {
      setDeletingAccount(false);
    }
  };

  const maxQuotaBytes = 2 * 1024 * 1024 * 1024;
  const storagePct = Math.min(100, (storageBytes / maxQuotaBytes) * 100);

  return (
    <motion.div initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="space-y-6 pb-16">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100">Settings</h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Configure appearance, AI behavior, TOTP 2FA security, active sessions, and privacy controls
        </p>
      </div>

      <SettingSection icon={Palette} title="Appearance" description={`Customize how ${APP_NAME} looks and feels for you`}>
        <ul className="space-y-3">
          <li className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors">
            <div className="flex items-center gap-3 min-w-0">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                <Moon className="h-4 w-4" />
              </div>
              <div>
                <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Theme</p>
                <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">Switch between light and dark mode</p>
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
            description="Reduce spacing and increase information density across all pages"
            checked={prefs.compact_mode}
            onChange={(val) => updatePref({ compact_mode: val })}
          />
          <ToggleRow
            title="Reduce Animations"
            description="Minimize motion effects globally (respects OS prefers-reduced-motion)"
            checked={prefs.reduce_animations}
            onChange={(val) => updatePref({ reduce_animations: val })}
          />
        </ul>
      </SettingSection>

      <SettingSection icon={Bell} title="Notifications" description="Control which real-time and reminder notifications are dispatched">
        <ul className="space-y-3">
          <ToggleRow title="Study Reminders" description="Reminders for upcoming Study Planner tasks" checked={prefs.study_reminders} onChange={(val) => updatePref({ study_reminders: val })} />
          <ToggleRow title="AI Suggestions" description="Personalized study recommendations" checked={prefs.ai_suggestions} onChange={(val) => updatePref({ ai_suggestions: val })} />
          <ToggleRow title="Quiz Results" description="Notify when a new quiz has been graded" checked={prefs.quiz_results} onChange={(val) => updatePref({ quiz_results: val })} />
          <ToggleRow title="Flashcard Reviews" description="Daily reminder to review due flashcards" checked={prefs.flashcard_reviews} onChange={(val) => updatePref({ flashcard_reviews: val })} />
          <ToggleRow title="Marketing" description="Occasional product updates and news" checked={prefs.marketing_emails} onChange={(val) => updatePref({ marketing_emails: val })} />
        </ul>
      </SettingSection>

      <SettingSection icon={Mic} title="Voice & Audio" description="Controls microphone input and text-to-speech playback across AI modules">
        <ul className="space-y-3">
          <ToggleRow title="Voice Input" description="Enable microphone buttons for AI Chat, AI Teacher, and Sympra" checked={prefs.voice_input} onChange={(val) => updatePref({ voice_input: val })} />
          <ToggleRow title="AI Voice Responses" description="Enable text-to-speech playback for AI responses" checked={prefs.ai_voice_responses} onChange={(val) => updatePref({ ai_voice_responses: val })} />
          <li className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors">
            <div className="flex items-center gap-3 min-w-0">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300">
                <Volume2 className="h-4 w-4" />
              </div>
              <div className="min-w-0">
                <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Voice Speed</p>
                <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">TTS rate (Slow 0.8x · Normal 1.0x · Fast 1.25x)</p>
              </div>
            </div>
            <select aria-label="Voice Speed" className="input-base w-full sm:w-32 h-9 text-xs" value={prefs.voice_speed} onChange={(e) => updatePref({ voice_speed: e.target.value })}>
              <option value="Slow">Slow</option>
              <option value="Normal">Normal</option>
              <option value="Fast">Fast</option>
            </select>
          </li>
        </ul>
      </SettingSection>

      <SettingSection icon={Eye} title="AI Behavior" description="Applied dynamically to AI Chat, Notes, Mind Map, Quiz, Flashcards, and AI Teacher">
        <ul className="space-y-3">
          <li className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4 hover:bg-slate-50 dark:hover:bg-slate-800/50 transition-colors">
            <div className="min-w-0">
              <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Response Detail Level</p>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">Adjust depth and token budget for AI explanations</p>
            </div>
            <select aria-label="Response Detail Level" className="input-base w-full sm:w-40 h-9 text-xs" value={prefs.response_detail_level} onChange={(e) => updatePref({ response_detail_level: e.target.value })}>
              <option value="Concise">Concise</option>
              <option value="Balanced">Balanced</option>
              <option value="Detailed">Detailed</option>
            </select>
          </li>
          <ToggleRow title="Always Include Citations" description="Attach document source citations and page excerpts to AI answers" checked={prefs.always_include_citations} onChange={(val) => updatePref({ always_include_citations: val })} />
          <ToggleRow title="Use Simplified Language" description="Prefer clearer explanations when teaching new topics" checked={prefs.use_simplified_language} onChange={(val) => updatePref({ use_simplified_language: val })} />
          <ToggleRow title="Adaptive Difficulty" description="Automatically adjust difficulty from your quiz & mock test performance" checked={prefs.adaptive_difficulty} onChange={(val) => updatePref({ adaptive_difficulty: val })} />
        </ul>
      </SettingSection>

      <SettingSection icon={Globe} title="Language & Subjects" description="Default language for AI responses & voice plus priority study subjects">
        <ul className="space-y-3">
          <li className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4">
            <div className="min-w-0">
              <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Preferred Language</p>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">Default language for AI Tutor, Notes, Flashcards & Speech</p>
            </div>
            <select aria-label="Preferred Language" className="input-base w-full sm:w-40 h-9 text-xs" value={prefs.language} onChange={(e) => updatePref({ language: e.target.value })}>
              <option value="English">English</option>
              <option value="Hindi">Hindi</option>
              <option value="Marathi">Marathi</option>
            </select>
          </li>
          <li className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4">
            <div className="min-w-0">
              <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Preferred Subjects</p>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">Hold Ctrl/Cmd to select multiple priority subjects</p>
            </div>
            <select
              aria-label="Preferred Subjects"
              className="input-base w-full sm:w-44 h-24 text-xs"
              multiple
              value={prefs.preferred_subjects}
              onChange={(e) => {
                const selected = Array.from(e.target.selectedOptions).map((o) => o.value);
                updatePref({ preferred_subjects: selected });
              }}
            >
              {SUBJECTS.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </li>
        </ul>
      </SettingSection>

      <SettingSection icon={KeyRound} title="Security, Two-Factor Auth & Sessions" description="Manage password, TOTP authenticator 2FA, and active login devices">
        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          <div className="grid grid-cols-1 gap-4">
            <Input label="Current Password" id="currentPassword" type="password" autoComplete="current-password" placeholder="••••••••" error={errors.currentPassword?.message} {...register("currentPassword")} />
            <Input label="New Password" id="newPassword" type="password" autoComplete="new-password" placeholder="Create a strong password" helperText="Use 8+ chars with uppercase, lowercase, numbers, and symbol" error={errors.newPassword?.message} {...register("newPassword")} />
            <Input label="Confirm New Password" id="confirmPassword" type="password" autoComplete="new-password" placeholder="Retype your new password" error={errors.confirmPassword?.message} {...register("confirmPassword")} />
          </div>
          <div className="pt-2">
            <Button type="submit" variant="primary" loading={isSubmitting} leftIcon={<Save className="h-4 w-4" />}>
              Update Password
            </Button>
          </div>
        </form>

        {/* TOTP Two-Factor Authentication */}
        <div className="mt-6 pt-6 border-t border-slate-200 dark:border-slate-800 space-y-4">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 rounded-xl border border-slate-200 dark:border-slate-800 p-4">
            <div className="flex items-start gap-3">
              <ShieldCheck className={cn("h-5 w-5 mt-0.5", prefs.two_factor_enabled ? "text-emerald-500" : "text-slate-400")} />
              <div>
                <p className="text-sm font-medium text-slate-900 dark:text-slate-100">
                  Authenticator App Two-Factor Authentication (TOTP)
                </p>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {prefs.two_factor_enabled
                    ? "Enabled — 6-digit TOTP or single-use backup code required at sign-in."
                    : "Protect your account with Google Authenticator, Authy, or 1Password."}
                </p>
              </div>
            </div>
            {prefs.two_factor_enabled ? (
              <Button size="sm" variant="outline" onClick={() => setDisable2faModal(true)}>
                Disable 2FA
              </Button>
            ) : (
              <Button size="sm" variant="primary" onClick={handleStart2faSetup}>
                Enable 2FA
              </Button>
            )}
          </div>

          {twoFactorSetup && (
            <form onSubmit={handleVerifyEnable2fa} className="rounded-xl border border-primary-200 dark:border-primary-800 bg-primary-50/40 dark:bg-primary-950/20 p-4 space-y-3">
              <p className="text-sm font-semibold text-slate-900 dark:text-white">Step 1: Add secret key to your Authenticator App</p>
              <div className="flex flex-wrap items-center gap-2 bg-white dark:bg-slate-900 p-2.5 rounded-lg border border-slate-200 dark:border-slate-700 font-mono text-xs">
                <span className="break-all flex-1">{twoFactorSetup.secret}</span>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  leftIcon={<Copy className="h-3.5 w-3.5" />}
                  onClick={() => {
                    navigator.clipboard?.writeText(twoFactorSetup.secret);
                    toast.success("Secret copied");
                  }}
                >
                  Copy
                </Button>
              </div>
              <p className="text-xs text-slate-500 break-all">URI: {twoFactorSetup.otpauth_uri}</p>
              <div className="flex flex-wrap items-center gap-2 pt-1">
                <input
                  type="text"
                  required
                  placeholder="Enter 6-digit code"
                  value={twoFactorCode}
                  onChange={(e) => setTwoFactorCode(e.target.value)}
                  className="input-base w-48"
                />
                <Button type="submit" size="sm" variant="primary">
                  Verify & Activate
                </Button>
                <Button type="button" size="sm" variant="ghost" onClick={() => setTwoFactorSetup(null)}>
                  Cancel
                </Button>
              </div>
            </form>
          )}

          {backupCodes.length > 0 && (
            <div className="rounded-xl border border-amber-300 dark:border-amber-800 bg-amber-50 dark:bg-amber-950/30 p-4 space-y-2">
              <p className="text-sm font-semibold text-amber-900 dark:text-amber-200">
                Save Your Single-Use Recovery Backup Codes
              </p>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 font-mono text-xs">
                {backupCodes.map((c) => (
                  <div key={c} className="rounded bg-white dark:bg-slate-900 px-2.5 py-1.5 text-center border border-amber-200 dark:border-amber-800">
                    {c}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Active Sessions Viewer */}
          <div className="space-y-2 pt-2">
            <div className="flex items-center justify-between">
              <p className="text-sm font-semibold text-slate-900 dark:text-slate-100 flex items-center gap-2">
                <Monitor className="h-4 w-4 text-primary-500" /> Active Login Sessions ({sessions.length})
              </p>
              <Button size="sm" variant="ghost" onClick={loadSettingsAndSessions}>
                Refresh
              </Button>
            </div>
            {sessions.length === 0 ? (
              <p className="text-xs text-slate-500">No active session records found.</p>
            ) : (
              <ul className="space-y-2">
                {sessions.map((s) => (
                  <li key={s.id} className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 rounded-xl border border-slate-200 dark:border-slate-800 p-3 text-xs">
                    <div className="min-w-0">
                      <p className="font-medium text-slate-900 dark:text-slate-100 truncate">
                        {s.user_agent || "Browser Session"}{" "}
                        {s.is_current && (
                          <span className="ml-1.5 rounded-full bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300 px-2 py-0.5 text-[10px]">
                            Current
                          </span>
                        )}
                      </p>
                      <p className="text-slate-500">
                        IP: {s.ip_address || "unknown"} · Active {formatRelativeTime(s.last_seen || s.created_at)}
                      </p>
                    </div>
                    {!s.is_current && (
                      <Button size="sm" variant="outline" leftIcon={<Trash2 className="h-3.5 w-3.5" />} onClick={() => handleRevokeSession(s.id)}>
                        Revoke
                      </Button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      </SettingSection>

      <SettingSection icon={Database} title="Data & Storage" description="Export your complete learning archive or permanently erase your account">
        <ul className="space-y-3">
          <li className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4">
            <div>
              <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Storage Used</p>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                {formatFileSize(storageBytes)} of 2 GB ({storagePct.toFixed(2)}%)
              </p>
            </div>
            <div className="w-full sm:w-40">
              <div className="h-2 rounded-full bg-slate-200 dark:bg-slate-800 overflow-hidden">
                <div className="h-full rounded-full bg-primary-600" style={{ width: `${Math.max(1, storagePct)}%` }} />
              </div>
            </div>
          </li>
          <li className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-slate-200 dark:border-slate-800 p-4">
            <div>
              <p className="text-sm font-medium text-slate-900 dark:text-slate-100">Export All Data (GDPR JSON)</p>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Includes profile, settings, analytics, documents, chats, quizzes, flashcards, notes, mind maps & mock tests
              </p>
            </div>
            <Button variant="outline" size="sm" loading={exporting} onClick={handleExportData}>
              Export JSON
            </Button>
          </li>
          <li className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between rounded-xl border border-danger-200 dark:border-danger-900 bg-danger-50/40 dark:bg-danger-950/20 p-4">
            <div>
              <p className="text-sm font-medium text-danger-700 dark:text-danger-400">Delete My Account</p>
              <p className="mt-0.5 text-xs text-danger-600/80 dark:text-danger-400/80">
                Permanently deletes your account, uploaded files, vector index, chats, quizzes, notes, and flashcards.
              </p>
            </div>
            <Button variant="danger" size="sm" onClick={() => setDeleteModalOpen(true)}>
              Delete Account
            </Button>
          </li>
        </ul>
      </SettingSection>

      {/* Disable 2FA Password Modal */}
      {disable2faModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <form onSubmit={handleDisable2faSubmit} className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-6 space-y-4 shadow-xl">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-bold text-slate-900 dark:text-white">Disable Two-Factor Auth</h3>
              <button type="button" onClick={() => setDisable2faModal(false)}>
                <X className="h-5 w-5 text-slate-400" />
              </button>
            </div>
            <Input
              label="Current Password"
              type="password"
              required
              value={disable2faPw}
              onChange={(e) => setDisable2faPw(e.target.value)}
            />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setDisable2faModal(false)}>Cancel</Button>
              <Button type="submit" variant="danger">Confirm Disable</Button>
            </div>
          </form>
        </div>
      )}

      {/* Cascade Delete Account Modal */}
      {deleteModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <form onSubmit={handleConfirmDeleteAccount} className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-6 space-y-4 shadow-xl">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-bold text-rose-600 dark:text-rose-400">Permanently Delete Account?</h3>
              <button type="button" onClick={() => setDeleteModalOpen(false)}>
                <X className="h-5 w-5 text-slate-400" />
              </button>
            </div>
            <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
              This action is irreversible. Your profile, uploaded documents, ChromaDB vector index, AI chats, saved notes, mind maps, oral exams, quizzes, flashcards, and study plans will be permanently wiped.
            </p>
            <Input
              label="Confirm with Current Password"
              type="password"
              required={!user?.oauth_providers || Object.keys(user.oauth_providers || {}).length === 0}
              value={deletePassword}
              onChange={(e) => setDeletePassword(e.target.value)}
              placeholder="Enter current password"
            />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="outline" onClick={() => setDeleteModalOpen(false)}>Cancel</Button>
              <Button type="submit" variant="danger" loading={deletingAccount}>Permanently Delete</Button>
            </div>
          </form>
        </div>
      )}
    </motion.div>
  );
};
