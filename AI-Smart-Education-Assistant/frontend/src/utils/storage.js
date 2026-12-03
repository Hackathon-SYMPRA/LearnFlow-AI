import { STORAGE_KEYS } from "@/constants";

export const storage = {
  get(key, defaultValue = null) {
    try {
      const item = localStorage.getItem(key);
      if (item === null) return defaultValue;
      return JSON.parse(item);
    } catch {
      return defaultValue;
    }
  },

  set(key, value) {
    try {
      localStorage.setItem(key, JSON.stringify(value));
    } catch {
      console.error("Failed to save to localStorage");
    }
  },

  remove(key) {
    try {
      localStorage.removeItem(key);
    } catch {
      console.error("Failed to remove from localStorage");
    }
  },

  clear() {
    try {
      Object.values(STORAGE_KEYS).forEach((key) => {
        localStorage.removeItem(key);
      });
    } catch {
      console.error("Failed to clear localStorage");
    }
  },
};

export const getUserStorageKey = (baseKey, userId) => {
  return userId ? `${baseKey}:${userId}` : baseKey;
};

const USER_SCOPED_KEYS = [
  STORAGE_KEYS.CURRENT_SUBJECT,
  STORAGE_KEYS.PINNED_CHATS,
  STORAGE_KEYS.RECENT_SEARCHES,
  STORAGE_KEYS.NOTIFICATIONS,
  STORAGE_KEYS.SUBJECTS,
  STORAGE_KEYS.FAVORITE_DOCS,
  STORAGE_KEYS.LAST_CHAT_SESSION,
];

export const clearAuthSession = (userId = null) => {
  const authKeys = [
    STORAGE_KEYS.TOKEN,
    STORAGE_KEYS.REFRESH_TOKEN,
    STORAGE_KEYS.USER,
    "edumind_csrf_token",
  ];
  authKeys.forEach((key) => {
    sessionStorage.remove(key);
    storage.remove(key);
  });
  USER_SCOPED_KEYS.forEach((key) => {
    storage.remove(key);
    sessionStorage.remove(key);
    if (userId) {
      storage.remove(getUserStorageKey(key, userId));
      sessionStorage.remove(getUserStorageKey(key, userId));
    }
  });
};

export const sessionStorage = {
  get(key, defaultValue = null) {
    try {
      const item = window.sessionStorage.getItem(key);
      if (item === null) return defaultValue;
      return JSON.parse(item);
    } catch {
      return defaultValue;
    }
  },

  set(key, value) {
    try {
      window.sessionStorage.setItem(key, JSON.stringify(value));
    } catch {
      console.error("Failed to save to sessionStorage");
    }
  },

  remove(key) {
    try {
      window.sessionStorage.removeItem(key);
    } catch {
      console.error("Failed to remove from sessionStorage");
    }
  },
};
