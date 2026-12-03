import React, {
  createContext,
  useContext,
  useState,
  useCallback,
  useEffect,
} from "react";
import { STORAGE_KEYS } from "@/constants";
import { clearAuthSession, sessionStorage as tabStorage, storage } from "@/utils/storage";
import { setMemoryAccessToken } from "@/services/apiClient";
import { authService } from "@/services";

const AuthContext = createContext(undefined);
const AUTH_CHANNEL_NAME = "learnflow_auth_sync";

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

const broadcastAuth = (type, payload = null) => {
  try {
    if (typeof BroadcastChannel !== "undefined") {
      const ch = new BroadcastChannel(AUTH_CHANNEL_NAME);
      ch.postMessage({ type, payload });
      ch.close();
    }
  } catch {
    // ignore unsupported BroadcastChannel
  }
};

export const AuthProvider = ({ children }) => {
  const [state, setState] = useState({
    user: null,
    isAuthenticated: false,
    isLoading: true,
    pendingTwoFactorToken: null,
  });

  useEffect(() => {
    let mounted = true;
    // Ensure raw JWT strings are never left behind in localStorage or sessionStorage
    storage.remove(STORAGE_KEYS.TOKEN);
    storage.remove(STORAGE_KEYS.REFRESH_TOKEN);
    storage.remove(STORAGE_KEYS.USER);
    tabStorage.remove(STORAGE_KEYS.TOKEN);
    tabStorage.remove(STORAGE_KEYS.REFRESH_TOKEN);

    const hydrate = async () => {
      try {
        const response = await authService.getCurrentUser();
        const freshUser = normalizeUser(response);
        if (mounted && freshUser) {
          tabStorage.set(STORAGE_KEYS.USER, freshUser);
          setState({
            user: freshUser,
            isAuthenticated: true,
            isLoading: false,
            pendingTwoFactorToken: null,
          });
          return;
        }
      } catch {
        // Cookie absent, expired, or unauthenticated
      }
      if (mounted) {
        setState({
          user: null,
          isAuthenticated: false,
          isLoading: false,
          pendingTwoFactorToken: null,
        });
      }
    };
    hydrate();

    let channel;
    if (typeof BroadcastChannel !== "undefined") {
      channel = new BroadcastChannel(AUTH_CHANNEL_NAME);
      channel.onmessage = (event) => {
        if (!mounted) return;
        const msg = event?.data;
        if (msg?.type === "LOGOUT") {
          clearAuthSession(null);
          setState({
            user: null,
            isAuthenticated: false,
            isLoading: false,
            pendingTwoFactorToken: null,
          });
        } else if (msg?.type === "LOGIN" || msg?.type === "USER_UPDATED") {
          const nextUser = normalizeUser(msg.payload);
          if (nextUser) {
            tabStorage.set(STORAGE_KEYS.USER, nextUser);
            setState({
              user: nextUser,
              isAuthenticated: true,
              isLoading: false,
              pendingTwoFactorToken: null,
            });
          } else {
            hydrate();
          }
        }
      };
    }

    return () => {
      mounted = false;
      channel?.close();
    };
  }, []);

  const login = useCallback(async (email, password, rememberMe = false) => {
    const response = await authService.login(email, password, rememberMe);
    const data = response?.data || {};
    if (data.requires_2fa && data.temp_token) {
      setState((prev) => ({
        ...prev,
        pendingTwoFactorToken: data.temp_token,
      }));
      return { requiresTwoFactor: true, tempToken: data.temp_token };
    }

    const user = normalizeUser(response);
    if (!user) {
      throw new Error("Invalid login response");
    }
    const tokens = response?.data?.tokens || {};
    if (tokens.access_token) {
      setMemoryAccessToken(tokens.access_token);
    }
    if (tokens.csrf_token) {
      tabStorage.set("edumind_csrf_token", tokens.csrf_token);
    }
    tabStorage.set(STORAGE_KEYS.USER, user);
    setState({
      user,
      isAuthenticated: true,
      isLoading: false,
      pendingTwoFactorToken: null,
    });
    broadcastAuth("LOGIN", user);
    return { requiresTwoFactor: false, user };
  }, []);

  const verifyTwoFactor = useCallback(async (tempToken, code) => {
    const response = await authService.verifyTwoFactor(tempToken, code);
    const user = normalizeUser(response);
    if (!user) {
      throw new Error("Invalid 2FA verification response");
    }
    const tokens = response?.data?.tokens || {};
    if (tokens.access_token) {
      setMemoryAccessToken(tokens.access_token);
    }
    if (tokens.csrf_token) {
      tabStorage.set("edumind_csrf_token", tokens.csrf_token);
    }
    tabStorage.set(STORAGE_KEYS.USER, user);
    setState({
      user,
      isAuthenticated: true,
      isLoading: false,
      pendingTwoFactorToken: null,
    });
    broadcastAuth("LOGIN", user);
    return user;
  }, []);

  const exchangeOAuth = useCallback(async (code) => {
    const response = await authService.exchangeOAuthCode(code);
    const user = normalizeUser(response);
    if (!user) {
      throw new Error("Invalid OAuth exchange response");
    }
    const tokens = response?.data?.tokens || {};
    if (tokens.access_token) {
      setMemoryAccessToken(tokens.access_token);
    }
    if (tokens.csrf_token) {
      tabStorage.set("edumind_csrf_token", tokens.csrf_token);
    }
    tabStorage.set(STORAGE_KEYS.USER, user);
    setState({
      user,
      isAuthenticated: true,
      isLoading: false,
      pendingTwoFactorToken: null,
    });
    broadcastAuth("LOGIN", user);
    return user;
  }, []);

  const register = useCallback(async (name, email, password, confirmPassword) => {
    const response = await authService.register(name, email, password, confirmPassword);
    const user = normalizeUser(response);
    const tokens = response?.data?.tokens || {};
    if (user && tokens.access_token) {
      setMemoryAccessToken(tokens.access_token);
      if (tokens.csrf_token) {
        tabStorage.set("edumind_csrf_token", tokens.csrf_token);
      }
      tabStorage.set(STORAGE_KEYS.USER, user);
      setState({
        user,
        isAuthenticated: true,
        isLoading: false,
        pendingTwoFactorToken: null,
      });
      broadcastAuth("LOGIN", user);
    }
    return response;
  }, []);

  const logout = useCallback(async () => {
    const activeUserId = state.user?.id || state.user?._id || null;
    setState((prev) => ({ ...prev, isLoading: true }));
    try {
      await authService.logout();
    } catch {
      // ignore logout API errors, still clear local auth state
    } finally {
      setMemoryAccessToken(null);
      clearAuthSession(activeUserId);
      setState({
        user: null,
        isAuthenticated: false,
        isLoading: false,
        pendingTwoFactorToken: null,
      });
      broadcastAuth("LOGOUT");
    }
  }, [state.user]);

  const refreshUser = useCallback(async () => {
    const response = await authService.getCurrentUser();
    const user = normalizeUser(response);
    if (user) {
      tabStorage.set(STORAGE_KEYS.USER, user);
      setState((prev) => ({ ...prev, user }));
      broadcastAuth("USER_UPDATED", user);
    }
    return user;
  }, []);

  return (
    <AuthContext.Provider
      value={{
        ...state,
        login,
        verifyTwoFactor,
        exchangeOAuth,
        register,
        logout,
        refreshUser,
      }}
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
