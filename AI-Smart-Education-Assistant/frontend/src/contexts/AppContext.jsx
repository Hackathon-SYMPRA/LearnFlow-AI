import React, {
  createContext,
  useContext,
  useState,
  useCallback,
  useEffect,
} from "react";
import { STORAGE_KEYS } from "@/constants";
import { storage } from "@/utils/storage";

const AppContext = createContext(undefined);

export const AppProvider = ({ children }) => {
  const [sidebarCollapsed, setSidebarCollapsedState] = useState(() =>
    Boolean(storage.get(STORAGE_KEYS.SIDEBAR_COLLAPSED, false)),
  );

  const [currentSubject, setCurrentSubjectState] = useState(() =>
    storage.get(STORAGE_KEYS.CURRENT_SUBJECT, null),
  );

  const [internetStatus, setInternetStatus] = useState({
    isOnline: navigator.onLine,
  });

  const [aiStatus] = useState({ isReady: true, activeModels: 3 });

  const [aiDisabled, setAiDisabled] = useState(!navigator.onLine);

  const [globalSearchOpen, setGlobalSearchOpen] = useState(false);

  useEffect(() => {
    const handleOnline = () => {
      setInternetStatus({ isOnline: true });
      setAiDisabled(false);
    };
    const handleOffline = () => {
      setInternetStatus({ isOnline: false });
      setAiDisabled(true);
    };
    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, []);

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

  const setCurrentSubject = useCallback((subject) => {
    setCurrentSubjectState(subject);
    if (subject) {
      storage.set(STORAGE_KEYS.CURRENT_SUBJECT, subject);
    } else {
      storage.remove(STORAGE_KEYS.CURRENT_SUBJECT);
    }
  }, []);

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
        aiDisabled,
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
