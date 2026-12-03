import React, {
  createContext,
  useContext,
  useEffect,
  useState,
  useCallback,
} from "react";
import { MotionConfig } from "framer-motion";
import { DEFAULT_THEME, STORAGE_KEYS } from "@/constants";
import { storage } from "@/utils/storage";

const ThemeContext = createContext(undefined);

export const ThemeProvider = ({ children }) => {
  const [theme, setThemeState] = useState(() => {
    const stored = storage.get(STORAGE_KEYS.THEME);
    if (stored === "light" || stored === "dark") return stored;
    if (
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches
    ) {
      return "dark";
    }
    return DEFAULT_THEME;
  });

  const [compactMode, setCompactModeState] = useState(() =>
    Boolean(storage.get("edumind_compact_mode", false)),
  );
  const [reduceAnimations, setReduceAnimationsState] = useState(() =>
    Boolean(storage.get("edumind_reduce_animations", false)),
  );

  useEffect(() => {
    const root = window.document.documentElement;
    if (theme === "dark") {
      root.classList.add("dark");
    } else {
      root.classList.remove("dark");
    }
    storage.set(STORAGE_KEYS.THEME, theme);
  }, [theme]);

  useEffect(() => {
    const root = window.document.documentElement;
    if (compactMode) {
      root.classList.add("compact");
    } else {
      root.classList.remove("compact");
    }
    storage.set("edumind_compact_mode", Boolean(compactMode));
  }, [compactMode]);

  useEffect(() => {
    const root = window.document.documentElement;
    const osReduced =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduceAnimations || osReduced) {
      root.classList.add("reduce-motion");
    } else {
      root.classList.remove("reduce-motion");
    }
    storage.set("edumind_reduce_animations", Boolean(reduceAnimations));
  }, [reduceAnimations]);

  const setTheme = useCallback((newTheme) => {
    if (newTheme === "light" || newTheme === "dark") {
      setThemeState(newTheme);
    }
  }, []);

  const toggleTheme = useCallback(() => {
    setThemeState((prev) => (prev === "light" ? "dark" : "light"));
  }, []);

  const setCompactMode = useCallback((val) => {
    setCompactModeState(Boolean(val));
  }, []);

  const setReduceAnimations = useCallback((val) => {
    setReduceAnimationsState(Boolean(val));
  }, []);

  return (
    <ThemeContext.Provider
      value={{
        theme,
        setTheme,
        toggleTheme,
        compactMode,
        setCompactMode,
        reduceAnimations,
        setReduceAnimations,
      }}
    >
      <MotionConfig reducedMotion={reduceAnimations ? "always" : "user"}>
        {children}
      </MotionConfig>
    </ThemeContext.Provider>
  );
};

export const useTheme = () => {
  const context = useContext(ThemeContext);
  if (!context) {
    throw new Error("useTheme must be used within a ThemeProvider");
  }
  return context;
};
