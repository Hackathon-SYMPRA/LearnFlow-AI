import React, { useState, useRef, useEffect } from "react";
import { Link, useNavigate } from "react-router-dom";
import { AnimatePresence, motion } from "framer-motion";
import {
  Menu,
  Search,
  Moon,
  Sun,
  Wifi,
  WifiOff,
  Sparkles,
  ChevronDown,
  UserCircle,
  Settings as SettingsIcon,
  LogOut,
  Volume2,
  VolumeX,
  Flame,
} from "lucide-react";
import { useTheme } from "@/contexts/ThemeContext";
import { useAuth } from "@/contexts/AuthContext";
import { useApp } from "@/contexts/AppContext";
import { useIsMobile } from "@/hooks";
import { ROUTES, SUBJECTS, STORAGE_KEYS } from "@/constants";
import { Button } from "@/components/ui/Button";
import { NotificationCenter, NotificationBell } from "./NotificationCenter";
import { cn, getInitials } from "@/utils/format";
import { CompactLogo } from "@/components/ui/CompactLogo";
import { analyticsService, notificationService } from "@/services";
import { storage } from "@/utils/storage";

export const Header = ({ onToggleSidebar }) => {
  const { theme, toggleTheme } = useTheme();
  const { user, logout } = useAuth();
  const {
    internetStatus,
    aiStatus,
    openGlobalSearch,
  } = useApp();
  const isMobile = useIsMobile();
  const navigate = useNavigate();

  const [notifOpen, setNotifOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [subjectOpen, setSubjectOpen] = useState(false);
  const [unreadCount, setUnreadCount] = useState(0);
  const [hasNewUnread, setHasNewUnread] = useState(false);
  const [streakDays, setStreakDays] = useState(0);
  const [soundEnabled, setSoundEnabled] = useState(() =>
    storage.get("edumind_sound_enabled", true),
  );

  const notifTriggerRef = useRef(null);
  const profileRef = useRef(null);
  const subjectRef = useRef(null);

  useEffect(() => {
    let active = true;
    const fetchCounts = async () => {
      try {
        const res = await notificationService.getCountUnread();
        if (active && res?.data?.unread_count !== undefined) {
          setUnreadCount(Number(res.data.unread_count));
        }
      } catch {
        // ignore transient errors
      }
    };
    fetchCounts();
    analyticsService.getOverview()
      .then((res) => {
        if (active && res?.data?.learning_streak !== undefined) {
          setStreakDays(Number(res.data.learning_streak));
        }
      })
      .catch(() => {});

    const onNotifUpdated = () => fetchCounts();
    window.addEventListener("notifications-updated", onNotifUpdated);
    return () => {
      active = false;
      window.removeEventListener("notifications-updated", onNotifUpdated);
    };
  }, []);

  const toggleSound = () => {
    setSoundEnabled((prev) => {
      const next = !prev;
      storage.set("edumind_sound_enabled", next);
      return next;
    });
  };

  useEffect(() => {
    if (notifOpen) setHasNewUnread(false);
  }, [notifOpen]);

  useEffect(() => {
    if (unreadCount > 0 && !notifOpen) {
      setHasNewUnread(true);
      const t = setTimeout(() => setHasNewUnread(false), 6000);
      return () => clearTimeout(t);
    }
  }, [unreadCount, notifOpen]);

  useEffect(() => {
    const handler = (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openGlobalSearch();
      }
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, [openGlobalSearch]);

  useEffect(() => {
    const handler = (e) => {
      if (profileRef.current && !profileRef.current.contains(e.target))
        setProfileOpen(false);
      if (subjectRef.current && !subjectRef.current.contains(e.target))
        setSubjectOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const handleLogout = async () => {
    await logout();
    navigate("/login");
  };

  return (
    <header
      className="sticky top-0 z-30 h-16 border-b border-white/20 bg-white/60 backdrop-blur-xl dark:border-white/10 dark:bg-surface-glass/80"
      role="banner"
    >
      <div className="flex h-full items-center gap-2 sm:gap-4 px-3 sm:px-6 min-w-0">
        {isMobile && (
          <button
            type="button"
            onClick={onToggleSidebar}
            className="btn-ghost h-9 w-9 sm:h-10 sm:w-10 shrink-0"
            aria-label="Open sidebar menu"
          >
            <Menu className="h-5 w-5" />
          </button>
        )}

        <div className="flex items-center gap-1.5 lg:hidden min-w-0 shrink">
          <CompactLogo size="28px" showWordmark={true} />
        </div>





        <div className="ml-auto flex items-center gap-1 sm:gap-2">
          
          {/* Flame Streak Counter */}
          <div className="hidden sm:flex items-center gap-1.5 px-3 py-1.5 rounded-full bg-flame-500/10 border border-flame-500/20 text-flame-600 dark:text-flame-400 font-semibold text-sm mr-2 shadow-[inset_0_0_10px_rgba(245,158,11,0.1)]">
            <Flame className="w-4 h-4 animate-flame-flicker" />
            <span>{streakDays} Day Streak</span>
          </div>
            <span
              className={cn(
                "hidden sm:inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium",
                internetStatus.isOnline
                  ? "border-accent-200 bg-accent-50 text-accent-700 dark:border-accent-900 dark:bg-accent-950/40 dark:text-accent-400"
                  : "border-danger-200 bg-danger-50 text-danger-700 dark:border-danger-900 dark:bg-danger-950/40 dark:text-danger-400",
              )}
              title={internetStatus.isOnline ? "Online" : "Offline"}
            >
              <span className="relative flex h-2 w-2">
                <span
                  className={cn(
                    "absolute inline-flex h-full w-full rounded-full opacity-75 animate-ping",
                    internetStatus.isOnline ? "bg-accent-500" : "bg-danger-500",
                  )}
                  aria-hidden="true"
                />

                <span
                  className={cn(
                    "relative inline-flex h-2 w-2 rounded-full",
                    internetStatus.isOnline ? "bg-accent-600" : "bg-danger-600",
                  )}
                  aria-hidden="true"
                />
              </span>
              {internetStatus.isOnline ? (
                <Wifi className="h-3 w-3" aria-hidden="true" />
              ) : (
                <WifiOff className="h-3 w-3" aria-hidden="true" />
              )}
              <span className="hidden xl:inline">
                {internetStatus.isOnline ? "Online" : "Offline"}
              </span>
            </span>

            <span
              className={cn(
                "hidden md:inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium",
                aiStatus.isReady && internetStatus.isOnline
                  ? "border-secondary-200 bg-secondary-50 text-secondary-700 dark:border-secondary-900 dark:bg-secondary-950/40 dark:text-secondary-400"
                  : "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-400",
              )}
              title={
                aiStatus.isReady && internetStatus.isOnline
                  ? `AI Ready (${aiStatus.activeModels} providers active)`
                  : "AI Provider Offline or Degraded"
              }
            >
              <span className="relative flex h-2 w-2">
                {aiStatus.isReady && internetStatus.isOnline && (
                  <span
                    className="absolute inline-flex h-full w-full rounded-full bg-secondary-500 opacity-75 animate-ping"
                    aria-hidden="true"
                  />
                )}
                <span
                  className={cn(
                    "relative inline-flex h-2 w-2 rounded-full",
                    aiStatus.isReady && internetStatus.isOnline
                      ? "bg-secondary-600"
                      : "bg-amber-500",
                  )}
                  aria-hidden="true"
                />
              </span>
              <Sparkles className="h-3 w-3" aria-hidden="true" />
              <span className="hidden xl:inline">
                {aiStatus.isReady && internetStatus.isOnline ? "AI Ready" : "AI Offline"}
              </span>
            </span>

          <button
            type="button"
            onClick={toggleSound}
            className="hidden sm:inline-flex btn-ghost h-10 w-10 text-slate-500 hover:text-electric-500 dark:text-slate-400 dark:hover:text-electric-400 transition-colors"
            aria-label={soundEnabled ? "Mute sounds" : "Enable sounds"}
          >
            {soundEnabled ? (
              <Volume2 className="h-5 w-5" />
            ) : (
              <VolumeX className="h-5 w-5 opacity-50" />
            )}
          </button>

          <button
            type="button"
            onClick={toggleTheme}
            className="btn-ghost h-9 w-9 sm:h-10 sm:w-10 shrink-0"
            aria-label={
              theme === "dark" ? "Switch to light mode" : "Switch to dark mode"
            }
          >
            {theme === "dark" ? (
              <Sun className="h-5 w-5" />
            ) : (
              <Moon className="h-5 w-5" />
            )}
          </button>

          <div className="relative" ref={notifTriggerRef}>
            <NotificationBell
              onClick={() => setNotifOpen((o) => !o)}
              unreadCount={unreadCount}
              hasNewUnread={hasNewUnread}
            />

            <NotificationCenter
              open={notifOpen}
              onClose={() => setNotifOpen(false)}
              triggerRef={notifTriggerRef}
            />
          </div>

          <div className="relative" ref={profileRef}>
            <button
              type="button"
              onClick={() => setProfileOpen((o) => !o)}
              className="flex items-center gap-2 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800 p-1 pr-2 transition-colors"
              aria-expanded={profileOpen}
              aria-haspopup="menu"
              aria-label="Open profile menu"
            >
              {user?.avatar ? (
                <img
                  src={user.avatar}
                  alt={user.name || user.full_name || "User"}
                  className="h-8 w-8 rounded-full object-cover"
                />
              ) : (
                <div className="flex h-8 w-8 items-center justify-center rounded-full bg-gradient-to-br from-primary-500 to-secondary-500 text-xs font-semibold text-white">
                  {user ? getInitials(user.name || user.full_name) : "U"}
                </div>
              )}
              <ChevronDown
                className={cn(
                  "hidden sm:block h-4 w-4 text-slate-500 transition-transform",
                  profileOpen && "rotate-180",
                )}
                aria-hidden="true"
              />
            </button>
            <AnimatePresence>
              {profileOpen && (
                <motion.div
                  initial={{ opacity: 0, y: -8, scale: 0.95 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: -8, scale: 0.95 }}
                  className="absolute right-0 top-12 z-50 w-56 rounded-xl border border-slate-200 bg-white shadow-dropdown dark:border-slate-800 dark:bg-slate-900 p-2"
                  role="menu"
                >
                  {user && (
                    <div className="px-3 py-2 border-b border-slate-200 dark:border-slate-800 mb-1">
                      <p className="text-sm font-semibold text-slate-900 dark:text-slate-100 truncate">
                        {user.name || user.full_name || "User"}
                      </p>
                      <p className="text-xs text-slate-500 dark:text-slate-400 truncate">
                        {user.email}
                      </p>
                    </div>
                  )}
                  <ul className="space-y-0.5">
                    <li>
                      <Link
                        to={ROUTES.profile}
                        onClick={() => setProfileOpen(false)}
                        className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                        role="menuitem"
                      >
                        <UserCircle className="h-4 w-4" />
                        Profile
                      </Link>
                    </li>
                    <li>
                      <Link
                        to={ROUTES.settings}
                        onClick={() => setProfileOpen(false)}
                        className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-sm text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                        role="menuitem"
                      >
                        <SettingsIcon className="h-4 w-4" />
                        Settings
                      </Link>
                    </li>
                  </ul>
                  <div className="mt-1 border-t border-slate-200 dark:border-slate-800 pt-1">
                    <Button
                      variant="ghost"
                      size="sm"
                      fullWidth
                      className="justify-start text-danger-600 hover:bg-danger-50 dark:text-danger-400 dark:hover:bg-danger-950/30"
                      onClick={handleLogout}
                      leftIcon={<LogOut className="h-4 w-4" />}
                    >
                      Logout
                    </Button>
                  </div>
                </motion.div>
              )}
            </AnimatePresence>
          </div>
        </div>
      </div>
    </header>
  );
};
