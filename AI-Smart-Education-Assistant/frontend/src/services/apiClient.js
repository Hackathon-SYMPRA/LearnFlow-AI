import axios from "axios";
import { API_BASE_URL, AXIOS_TIMEOUT, STORAGE_KEYS } from "@/constants";
import { clearAuthSession, sessionStorage as tabStorage } from "@/utils/storage";

const SAFE_METHODS = new Set(["get", "head", "options"]);

// Ephemeral in-memory access token fallback (never stored in localStorage/sessionStorage)
let memoryAccessToken = null;
// Single-flight refresh promise prevents concurrent dashboard requests from racing single-use refresh rotation
let refreshPromise = null;

export const setMemoryAccessToken = (token) => {
  memoryAccessToken = token || null;
};

export const readCsrfToken = () => {
  if (typeof document !== "undefined") {
    const match = document.cookie.match(/(?:^|;\s*)csrf_token=([^;]+)/);
    if (match) return decodeURIComponent(match[1]);
  }
  return tabStorage.get("edumind_csrf_token", "") || "";
};

class ApiClient {
  constructor() {
    this.instance = axios.create({
      baseURL: API_BASE_URL,
      timeout: AXIOS_TIMEOUT,
      withCredentials: true,
      headers: {
        "Content-Type": "application/json",
      },
    });

    this.setupInterceptors();
  }

  setupInterceptors() {
    this.instance.interceptors.request.use(
      (config) => {
        const token = memoryAccessToken || tabStorage.get(STORAGE_KEYS.TOKEN);
        if (token && config.headers) {
          config.headers.Authorization = `Bearer ${token}`;
        }
        const method = String(config.method || "get").toLowerCase();
        if (!SAFE_METHODS.has(method) && config.headers) {
          const csrf = readCsrfToken();
          if (csrf) {
            config.headers["X-CSRF-Token"] = csrf;
          }
        }
        return config;
      },
      (error) => Promise.reject(error),
    );

    this.instance.interceptors.response.use(
      (response) => response,
      async (error) => {
        const originalRequest = error.config;
        const reqUrl = String(originalRequest?.url || "");
        const isAuthCredentialEndpoint =
          reqUrl.includes("/auth/login") ||
          reqUrl.includes("/auth/refresh") ||
          reqUrl.includes("/auth/register") ||
          reqUrl.includes("/auth/2fa/verify") ||
          reqUrl.includes("/auth/oauth/");

        let refreshAttempted = false;
        let refreshFailed = false;

        if (
          error.response?.status === 401 &&
          originalRequest &&
          !originalRequest._retry &&
          !isAuthCredentialEndpoint
        ) {
          originalRequest._retry = true;
          refreshAttempted = true;
          try {
            if (!refreshPromise) {
              const csrf = readCsrfToken();
              refreshPromise = axios
                .post(
                  `${API_BASE_URL}/auth/refresh`,
                  {},
                  {
                    withCredentials: true,
                    headers: csrf ? { "X-CSRF-Token": csrf } : {},
                  },
                )
                .finally(() => {
                  refreshPromise = null;
                });
            }
            const refreshRes = await refreshPromise;
            const tokens = refreshRes.data?.data || refreshRes.data;
            if (tokens?.csrf_token) {
              tabStorage.set("edumind_csrf_token", tokens.csrf_token);
            }
            if (tokens?.access_token) {
              setMemoryAccessToken(tokens.access_token);
              originalRequest.headers.Authorization = `Bearer ${tokens.access_token}`;
            }
            return this.instance(originalRequest);
          } catch {
            refreshFailed = true;
          }
        }

        if (
          error.response?.status === 401 &&
          !reqUrl.includes("/auth/login") &&
          !reqUrl.includes("/auth/register") &&
          !reqUrl.includes("/auth/2fa/verify") &&
          !reqUrl.includes("/auth/oauth/") &&
          (!refreshAttempted || refreshFailed || originalRequest?._retry)
        ) {
          const hadActiveSession = Boolean(memoryAccessToken || tabStorage.get(STORAGE_KEYS.USER));
          setMemoryAccessToken(null);
          const cachedUser = tabStorage.get(STORAGE_KEYS.USER);
          clearAuthSession(cachedUser?.id || cachedUser?._id || null);
          const path = window.location.pathname;
          if (
            hadActiveSession &&
            !originalRequest?.skipSessionRedirect &&
            !path.includes("/login") &&
            !path.includes("/register") &&
            !path.includes("/session-expired") &&
            !path.includes("/forgot-password") &&
            !path.includes("/reset-password") &&
            !path.includes("/verify-email")
          ) {
            window.location.href = "/session-expired";
          }
        }
        return Promise.reject(this.normalizeError(error));
      },
    );
  }

  normalizeError(error) {
    const data = error.response?.data;
    const message =
      data?.message ||
      data?.detail ||
      error.message ||
      "An unexpected error occurred. Please try again.";
    const normalizedError = new Error(message);
    normalizedError.status = error.response?.status;
    normalizedError.code = data?.error || data?.code;
    normalizedError.details = data?.validation_details || data?.details;
    return normalizedError;
  }

  async get(url, config) {
    const response = await this.instance.get(url, config);
    return response.data;
  }

  async post(url, data, config) {
    const response = await this.instance.post(url, data, config);
    return response.data;
  }

  async put(url, data, config) {
    const response = await this.instance.put(url, data, config);
    return response.data;
  }

  async patch(url, data, config) {
    const response = await this.instance.patch(url, data, config);
    return response.data;
  }

  async delete(url, config) {
    const response = await this.instance.delete(url, config);
    return response.data;
  }

  async download(url, config) {
    const response = await this.instance.get(url, {
      ...config,
      responseType: "blob",
    });
    return response.data;
  }

  async upload(url, formData, onProgress, config = {}) {
    const response = await this.instance.post(url, formData, {
      ...config,
      headers: {
        "Content-Type": "multipart/form-data",
        ...(config.headers || {}),
      },
      timeout: 300000,
      onUploadProgress: (progressEvent) => {
        if (onProgress && progressEvent.total) {
          const percent = Math.round(
            (progressEvent.loaded * 100) / progressEvent.total,
          );
          onProgress(percent);
        }
      },
    });
    return response.data;
  }

  stream(url, data, onChunk, onDone, onError, options = {}) {
    const token = tabStorage.get(STORAGE_KEYS.TOKEN);
    const csrf = readCsrfToken();
    const controller = new AbortController();
    const timeoutMs = options.timeoutMs ?? 45000;
    let timedOut = false;
    let userAborted = false;
    const resetTimer = () => {
      if (timeoutId) clearTimeout(timeoutId);
      timeoutId = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs);
    };
    let timeoutId = null;
    resetTimer();

    fetch(`${API_BASE_URL}${url}`, {
      method: "POST",
      credentials: "include",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(csrf ? { "X-CSRF-Token": csrf } : {}),
      },
      body: JSON.stringify(data),
      signal: controller.signal,
    })
      .then(async (response) => {
        if (response.status === 401) {
          const cachedUser = tabStorage.get(STORAGE_KEYS.USER);
          clearAuthSession(cachedUser?.id || cachedUser?._id || null);
          const path = window.location.pathname;
          if (!path.includes("/login") && !path.includes("/session-expired")) {
            window.location.href = "/session-expired";
          }
          throw new Error("Session expired. Please log in again.");
        }
        if (!response.ok) {
          let errMsg = `HTTP error! status: ${response.status}`;
          try {
            const errJson = await response.json();
            errMsg = errJson?.message || errJson?.detail || errMsg;
          } catch {
            // ignore non-JSON error body
          }
          throw new Error(errMsg);
        }
        const reader = response.body?.getReader();
        if (!reader) {
          throw new Error("No response body");
        }
        const decoder = new TextDecoder();
        let streaming = true;
        while (streaming) {
          const { done, value } = await reader.read();
          if (done) {
            streaming = false;
            if (timeoutId) clearTimeout(timeoutId);
            onDone();
            break;
          }
          resetTimer();
          onChunk(decoder.decode(value, { stream: true }));
        }
      })
      .catch((err) => {
        if (timeoutId) clearTimeout(timeoutId);
        if (timedOut) {
          onError(new Error("AI response timed out. Please retry."));
          return;
        }
        if (err?.name === "AbortError" || userAborted) {
          onDone();
          return;
        }
        onError(err);
      });

    return () => {
      userAborted = true;
      if (timeoutId) clearTimeout(timeoutId);
      controller.abort();
    };
  }
}

export const api = new ApiClient();
