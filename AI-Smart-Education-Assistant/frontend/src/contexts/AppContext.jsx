import React, {
  createContext,
  useContext,
  useState,
  useCallback,
  useEffect,
  useRef,
} from "react";
import { STORAGE_KEYS } from "@/constants";
import { getUserStorageKey, storage } from "@/utils/storage";
import { useAuth } from "@/contexts/AuthContext";
import { useTheme } from "@/contexts/ThemeContext";
import { healthService, settingsService } from "@/services";

const AppContext = createContext(undefined);
const SYNC_CHANNEL_NAME = "learnflow_data_sync";

const DEFAULT_PREFS = {
  theme: "dark",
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
  always_include_citations: true,
  use_simplified_language: false,
  adaptive_difficulty: true,
  response_detail_level: "Balanced",
  language: "English",
  preferred_subjects: [],
};

export const AppProvider = ({ children }) => {
  const { user, isAuthenticated } = useAuth();
  const { setTheme, setCompactMode, setReduceAnimations } = useTheme();
  const userId = user?.id || user?._id || null;
  const subjectStorageKey = getUserStorageKey(STORAGE_KEYS.CURRENT_SUBJECT, userId);

  const [sidebarCollapsed, setSidebarCollapsedState] = useState(() =>
    Boolean(storage.get(STORAGE_KEYS.SIDEBAR_COLLAPSED, false)),
  );

  const [currentSubject, setCurrentSubjectState] = useState(() =>
    userId ? storage.get(subjectStorageKey, null) : null,
  );

  const [appSettings, setAppSettings] = useState(DEFAULT_PREFS);
  const [invalidationVersion, setInvalidationVersion] = useState(0);
  const settingsSeqRef = useRef(0);

  useEffect(() => {
    setCurrentSubjectState(userId ? storage.get(subjectStorageKey, null) : null);
  }, [userId, subjectStorageKey]);

  const [internetStatus, setInternetStatus] = useState({
    isOnline: navigator.onLine,
  });

  const [aiStatus, setAiStatus] = useState({
    isReady: false,
    activeModels: 0,
    providers: {},
    checked: false,
  });

  const [aiDisabled, setAiDisabled] = useState(!navigator.onLine);
  const [globalSearchOpen, setGlobalSearchOpen] = useState(false);

  const refreshAiHealth = useCallback(async () => {
    if (!navigator.onLine) {
      setAiStatus({ isReady: false, activeModels: 0, providers: {}, checked: true });
      setAiDisabled(true);
      return;
    }
    try {
      const res = await healthService.ai();
      const d = res?.data || {};
      const ready = Boolean(d.isReady);
      setAiStatus({
        isReady: ready,
        activeModels: Number(d.activeModels || 0),
        providers: d.providers || {},
        checked: true,
      });
      setAiDisabled(!ready);
    } catch {
      setAiStatus({ isReady: false, activeModels: 0, providers: {}, checked: true });
      setAiDisabled(true);
    }
  }, []);

  const applySettingsSnapshot = useCallback(
    (raw, fromFetch = false) => {
      if (!raw || typeof raw !== "object") return;
      if (!fromFetch) {
        settingsSeqRef.current += 1;
      }
      setAppSettings((prev) => ({ ...prev, ...raw }));
      if (raw.theme === "light" || raw.theme === "dark") setTheme(raw.theme);
      if (typeof raw.compact_mode === "boolean") setCompactMode(raw.compact_mode);
      if (typeof raw.reduce_animations === "boolean") setReduceAnimations(raw.reduce_animations);
    },
    [setTheme, setCompactMode, setReduceAnimations],
  );

  const refreshSettings = useCallback(async () => {
    if (!isAuthenticated) return;
    const reqId = ++settingsSeqRef.current;
    try {
      const res = await settingsService.get();
      if (res?.data && reqId === settingsSeqRef.current) {
        applySettingsSnapshot(res.data, true);
      }
    } catch {
      // ignore
    }
  }, [isAuthenticated, applySettingsSnapshot]);

  useEffect(() => {
    refreshAiHealth();
    const timer = setInterval(refreshAiHealth, 60000);
    return () => clearInterval(timer);
  }, [refreshAiHealth]);

  useEffect(() => {
    if (isAuthenticated) {
      refreshSettings();
    } else {
      setAppSettings(DEFAULT_PREFS);
    }
  }, [isAuthenticated, refreshSettings]);

  const invalidateScope = useCallback((scope = "all", broadcast = true) => {
    setInvalidationVersion((v) => v + 1);
    if (scope === "settings") {
      refreshSettings();
    }
    if (broadcast) {
      try {
        if (typeof BroadcastChannel !== "undefined") {
          const ch = new BroadcastChannel(SYNC_CHANNEL_NAME);
          ch.postMessage({ type: "INVALIDATE", scope });
          ch.close();
        }
      } catch {
        // ignore
      }
    }
  }, [refreshSettings]);

  useEffect(() => {
    let channel;
    if (typeof BroadcastChannel !== "undefined") {
      channel = new BroadcastChannel(SYNC_CHANNEL_NAME);
      channel.onmessage = (event) => {
        if (event?.data?.type === "INVALIDATE") {
          invalidateScope(event.data.scope || "all", false);
        }
      };
    }
    return () => channel?.close();
  }, [invalidateScope]);

  useEffect(() => {
    const handleOnline = () => {
      setInternetStatus({ isOnline: true });
      refreshAiHealth();
    };
    const handleOffline = () => {
      setInternetStatus({ isOnline: false });
      setAiStatus((prev) => ({ ...prev, isReady: false }));
      setAiDisabled(true);
    };
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, [refreshAiHealth]);

  const openGlobalSearch = useCallback(() => setGlobalSearchOpen(true), []);
  const closeGlobalSearch = useCallback(() => setGlobalSearchOpen(false), []);
  const toggleGlobalSearch = useCallback(
    () => setGlobalSearchOpen((o) => !o),
    [],
  );

  const setSidebarCollapsed = useCallback((collapsedOrUpdater) => {
    setSidebarCollapsedState((prev) => {
      const next =
        typeof collapsedOrUpdater === "function"
          ? collapsedOrUpdater(prev)
          : collapsedOrUpdater;
      storage.set(STORAGE_KEYS.SIDEBAR_COLLAPSED, next);
      return next;
    });
  }, []);

  const toggleSidebar = useCallback(() => {
    setSidebarCollapsed((prev) => !prev);
  }, [setSidebarCollapsed]);

  const setCurrentSubject = useCallback(
    (subject) => {
      setCurrentSubjectState(subject);
      if (!userId) return;
      if (subject) {
        storage.set(subjectStorageKey, subject);
      } else {
        storage.remove(subjectStorageKey);
      }
    },
    [userId, subjectStorageKey],
  );

  return (
    <AppContext.Provider
      value={{
        sidebarCollapsed,
        setSidebarCollapsed,
        toggleSidebar,
        currentSubject,
        setCurrentSubject,
        internetStatus,
        aiStatus,
        refreshAiHealth,
        aiDisabled,
        appSettings,
        applySettingsSnapshot,
        refreshSettings,
        invalidationVersion,
        invalidateScope,
        globalSearchOpen,
        openGlobalSearch,
        closeGlobalSearch,
        toggleGlobalSearch,
      }}
    >
      {children}
    </AppContext.Provider>
  );
};

export const useApp = () => {
  const context = useContext(AppContext);
  if (!context) {
    throw new Error("useApp must be used within an AppProvider");
  }
  return context;
};
