import React, {
  createContext,
  useContext,
  useState,
  useCallback,
  useEffect,
} from "react";
import { STORAGE_KEYS } from "@/constants";
import { storage } from "@/utils/storage";
import { authService } from "@/services";

const AuthContext = createContext(undefined);

const normalizeUser = (u) => {
  if (!u) return null;
  const rawUser = u.data ? (u.data.user || u.data) : u;
  if (!rawUser || typeof rawUser !== "object") return null;

  const userObj = { ...rawUser };
  if (userObj.full_name && !userObj.name) {
    userObj.name = userObj.full_name;
  }
  if (userObj.name && !userObj.full_name) {
    userObj.full_name = userObj.name;
  }
  return userObj;
};

export const AuthProvider = ({ children }) => {
  const [state, setState] = useState({
    user: null,
    token: null,
    isAuthenticated: false,
    isLoading: true,
  });

  useEffect(() => {
    let mounted = true;
    const init = async () => {
      const token = storage.get(STORAGE_KEYS.TOKEN);
      const user = storage.get(STORAGE_KEYS.USER);
      if (token && user) {
        setState({ user: normalizeUser(user), token, isAuthenticated: true, isLoading: false });
        try {
          const response = await authService.getCurrentUser();
          const freshUser = normalizeUser(response);
          if (mounted && freshUser) {
            storage.set(STORAGE_KEYS.USER, freshUser);
            setState((prev) => ({ ...prev, user: freshUser }));
          }
        } catch {
          // 401 is handled by apiClient interceptor; ignore transient network error
        }
      } else {
        setState({
          user: null,
          token: null,
          isAuthenticated: false,
          isLoading: false,
        });
      }
    };
    init();
    return () => {
      mounted = false;
    };
  }, []);

  const login = useCallback(async (email, password) => {
    setState((prev) => ({ ...prev, isLoading: true }));
    try {
      const response = await authService.login(email, password);
      const user = normalizeUser(response);
      const tokens = response.data?.tokens || response.tokens || response;
      const token = tokens?.access_token;
      const refreshToken = tokens?.refresh_token;
      if (!token) {
        throw new Error("Invalid login response: missing access token");
      }
      storage.set(STORAGE_KEYS.TOKEN, token);
      if (refreshToken) {
        storage.set(STORAGE_KEYS.REFRESH_TOKEN, refreshToken);
      }
      storage.set(STORAGE_KEYS.USER, user);
      setState({ user, token, isAuthenticated: true, isLoading: false });
    } catch (error) {
      setState((prev) => ({ ...prev, isLoading: false }));
      throw error;
    }
  }, []);

  const register = useCallback(async (name, email, password) => {
    setState((prev) => ({ ...prev, isLoading: true }));
    try {
      const response = await authService.register(name, email, password);
      const user = normalizeUser(response);
      const tokens = response.data?.tokens || response.tokens || response;
      const token = tokens?.access_token;
      const refreshToken = tokens?.refresh_token;
      if (!token) {
        throw new Error("Invalid registration response: missing access token");
      }
      storage.set(STORAGE_KEYS.TOKEN, token);
      if (refreshToken) {
        storage.set(STORAGE_KEYS.REFRESH_TOKEN, refreshToken);
      }
      storage.set(STORAGE_KEYS.USER, user);
      setState({ user, token, isAuthenticated: true, isLoading: false });
    } catch (error) {
      setState((prev) => ({ ...prev, isLoading: false }));
      throw error;
    }
  }, []);

  const logout = useCallback(async () => {
    setState((prev) => ({ ...prev, isLoading: true }));
    try {
      await authService.logout();
    } catch {
      // ignore logout API errors, still clear local auth state
    } finally {
      storage.remove(STORAGE_KEYS.TOKEN);
      storage.remove(STORAGE_KEYS.REFRESH_TOKEN);
      storage.remove(STORAGE_KEYS.USER);
      setState({
        user: null,
        token: null,
        isAuthenticated: false,
        isLoading: false,
      });
    }
  }, []);

  const refreshUser = useCallback(async () => {
    const response = await authService.getCurrentUser();
    const user = normalizeUser(response);
    if (user) {
      storage.set(STORAGE_KEYS.USER, user);
      setState((prev) => ({ ...prev, user }));
    }
    return user;
  }, []);

  return (
    <AuthContext.Provider
      value={{ ...state, login, register, logout, refreshUser }}
    >
      {children}
    </AuthContext.Provider>
  );
};

export const useAuth = () => {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
};
