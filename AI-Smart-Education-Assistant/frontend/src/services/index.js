import { api } from "./apiClient";

export const authService = {
  async login(email, password, rememberMe = false) {
    return api.post("/auth/login", {
      email: String(email || "").trim(),
      password,
      remember_me: Boolean(rememberMe),
    });
  },

  async verifyTwoFactor(tempToken, code) {
    return api.post("/auth/2fa/verify", { temp_token: tempToken, code });
  },

  async register(name, email, password, confirmPassword) {
    return api.post("/auth/register", {
      full_name: String(name || "").trim(),
      email: String(email || "").trim(),
      password,
      confirm_password: confirmPassword ?? password,
    });
  },

  async verifyEmail(tokenOrPayload) {
    if (tokenOrPayload && typeof tokenOrPayload === "object") {
      return api.post("/auth/verify-email", {
        email: String(tokenOrPayload.email || "").trim(),
        code: String(tokenOrPayload.code || "").trim(),
      });
    }
    return api.post("/auth/verify-email", { token: tokenOrPayload });
  },

  async resendVerification(email) {
    return api.post("/auth/resend-verification", {
      email: String(email || "").trim(),
    });
  },

  async getOAuthUrl(provider) {
    return api.get(`/auth/oauth/${provider}/url`);
  },

  async exchangeOAuthCode(code) {
    return api.post("/auth/oauth/exchange", { code });
  },

  async logout() {
    return api.post("/auth/logout", {});
  },

  async getCurrentUser(config = {}) {
    return api.get("/users/me", { skipSessionRedirect: true, ...config });
  },

  async forgotPassword(email) {
    return api.post("/auth/forgot-password", {
      email: String(email || "").trim(),
    });
  },

  async refresh(refreshToken) {
    return api.post("/auth/refresh", refreshToken ? { refresh_token: refreshToken } : {});
  },

  async resetPassword(token, newPassword, confirmPassword) {
    return api.post("/auth/reset-password", {
      token,
      new_password: newPassword,
      confirm_new_password: confirmPassword || newPassword,
    });
  },
};

export const healthService = {
  async ai() {
    return api.get("/health/ai");
  },
};

export const documentService = {
  async list() {
    return api.get("/documents");
  },

  async upload(file, subject, onProgress, config = {}) {
    const formData = new FormData();
    formData.append("file", file);
    if (subject) formData.append("subject", subject);
    return api.upload("/documents", formData, onProgress, config);
  },

  async remove(id) {
    return api.delete(`/documents/${id}`);
  },

  async getById(id) {
    return api.get(`/documents/${id}`);
  },

  async update(id, partial) {
    return api.patch(`/documents/${id}`, partial);
  },

  async rename(id, name) {
    return api.patch(`/documents/${id}`, { original_name: name });
  },

  async replace(id, file, onProgress) {
    const formData = new FormData();
    formData.append("file", file);
    return api.upload(`/documents/${id}/replace`, formData, onProgress);
  },

  async download(id) {
    return api.download(`/documents/${id}/download`);
  },

  async favoriteToggle(id) {
    return api.post(`/documents/${id}/favorite`);
  },

  async duplicateDetect(name, size) {
    return api.post("/documents/detect-duplicate", { original_name: name, file_size: size });
  },
};

export const chatService = {
  async listSessions(params = {}) {
    return api.get("/chat/sessions", { params });
  },

  async createSession(title, documentIds = [], chatType = "General", language = "English") {
    return api.post("/chat/sessions", { title, documentIds, chat_type: chatType, language });
  },

  async getSession(id) {
    return api.get(`/chat/sessions/${id}`);
  },

  async getSessionMessages(id, skip = 0, limit = 50) {
    return api.get(`/chat/sessions/${id}/messages`, { params: { skip, limit } });
  },

  async sendMessage(sessionId, message, options = {}) {
    return api.post(`/chat/sessions/${sessionId}/messages`, { message, ...options });
  },

  async regenerateSession(sessionId, options = {}) {
    return api.post(`/chat/sessions/${sessionId}/regenerate`, options);
  },

  async deleteSession(id) {
    return api.delete(`/chat/sessions/${id}`);
  },

  streamMessage(sessionId, message, options = {}, onChunk, onDone, onError) {
    return api.stream(
      `/chat/sessions/${sessionId}/messages/stream`,
      { message, ...options },
      onChunk,
      onDone,
      onError,
    );
  },

  async renameSession(id, title) {
    return api.patch(`/chat/sessions/${id}`, { title });
  },

  async updateSession(id, data) {
    return api.patch(`/chat/sessions/${id}`, data);
  },

  async pinSession(id, pinned) {
    return api.patch(`/chat/sessions/${id}`, { pinned: pinned ?? true });
  },

  async shareSession(id) {
    return api.post(`/chat/sessions/${id}/share`);
  },

  async revokeShare(id) {
    return api.delete(`/chat/sessions/${id}/share`);
  },

  async getSharedSession(shareId) {
    return api.get(`/chat/sessions/shared/${shareId}`);
  },

  async exportSession(id) {
    return api.download(`/chat/sessions/${id}/export`);
  },

  async continueSession(id) {
    return api.post(`/chat/sessions/${id}/continue`);
  },
};

export const quizService = {
  async list() {
    return api.get("/quizzes");
  },

  async generate(documentIds, options) {
    return api.post("/quizzes/generate", { documentIds, ...options });
  },

  async getById(id) {
    return api.get(`/quizzes/${id}`);
  },

  async start(id) {
    return api.post(`/quizzes/${id}/start`);
  },

  async saveDraft(id, draft_answers) {
    return api.patch(`/quizzes/${id}/draft`, { draft_answers });
  },

  async submitAttempt(quizId, attemptPayload) {
    if (attemptPayload && typeof attemptPayload === "object" && "answers" in attemptPayload) {
      return api.post(`/quizzes/${quizId}/attempts`, {
        answers: attemptPayload.answers || {},
        duration: attemptPayload.duration,
        idempotency_key: attemptPayload.idempotency_key,
      });
    }
    return api.post(`/quizzes/${quizId}/attempts`, { answers: attemptPayload || {} });
  },

  async listAttempts(quizId) {
    return api.get(`/quizzes/${quizId}/attempts`);
  },
};

export const flashcardService = {
  async list(params = {}) {
    return api.get("/flashcards", { params });
  },

  async listDecks() {
    return api.get("/flashcards/decks");
  },

  async generate(documentIds, options = {}, requestOptions = {}) {
    return api.post(
      "/flashcards/generate",
      { documentIds, ...options },
      requestOptions,
    );
  },

  async create(card) {
    return api.post("/flashcards", card);
  },

  async update(id, card) {
    return api.put(`/flashcards/${id}`, card);
  },

  async remove(id) {
    return api.delete(`/flashcards/${id}`);
  },

  async review(id, payload = { quality: 4 }) {
    const body =
      typeof payload === "number"
        ? { quality: payload }
        : typeof payload === "string"
          ? { rating: payload }
          : payload;
    return api.post(`/flashcards/${id}/review`, body);
  },

  async regenerate(id) {
    return api.post(`/flashcards/${id}/regenerate`);
  },

  async renameDeck(oldName, newName) {
    return api.patch("/flashcards/decks/rename", {
      old_name: oldName,
      new_name: newName,
    });
  },

  async deleteDeck(deckName) {
    return api.delete(`/flashcards/decks/${encodeURIComponent(deckName)}`);
  },

  async exportCsv(deckName = null) {
    const qs = deckName
      ? `?format=csv&deck_name=${encodeURIComponent(deckName)}`
      : "?format=csv";
    return api.download(`/flashcards/export${qs}`);
  },
};

export const plannerService = {
  async list() {
    return api.get("/study-plans");
  },

  async generate(options) {
    const tzOffset = new Date().getTimezoneOffset();
    return api.post("/study-plans/generate", {
      tz_offset_minutes: tzOffset,
      ...options,
    });
  },

  async create(plan) {
    const tzOffset = new Date().getTimezoneOffset();
    return api.post("/study-plans", {
      tz_offset_minutes: tzOffset,
      ...plan,
    });
  },

  async update(id, plan) {
    const tzOffset = new Date().getTimezoneOffset();
    return api.put(`/study-plans/${id}`, {
      tz_offset_minutes: tzOffset,
      ...plan,
    });
  },

  async remove(id) {
    return api.delete(`/study-plans/${id}`);
  },

  async syncReminders() {
    const tzOffset = new Date().getTimezoneOffset();
    return api.post("/study-plans/reminders/sync", {
      tz_offset_minutes: tzOffset,
    });
  },
};

export const analyticsService = {
  async getOverview(days = 14) {
    const tzOffset = new Date().getTimezoneOffset();
    return api.get("/analytics/overview", {
      params: { days, tz_offset_minutes: tzOffset },
    });
  },
  async getTimeseries(days = 30) {
    const tzOffset = new Date().getTimezoneOffset();
    return api.get("/analytics/timeseries", {
      params: { days, tz_offset_minutes: tzOffset },
    });
  },
  async logStudySession(durationMinutes, subject, idempotencyKey) {
    const tzOffset = new Date().getTimezoneOffset();
    return api.post("/analytics/study-session", {
      duration_minutes: durationMinutes,
      subject,
      idempotency_key: idempotencyKey,
      tz_offset_minutes: tzOffset,
    });
  },
};

export const notificationService = {
  async list() {
    return api.get("/notifications");
  },

  async markRead(id) {
    return api.patch(`/notifications/${id}/read`);
  },

  async markAllRead() {
    return api.post("/notifications/read-all");
  },

  async remove(id) {
    return api.delete(`/notifications/${id}`);
  },

  async clearAll() {
    return api.delete("/notifications");
  },

  async getCountUnread() {
    return api.get("/notifications/unread-count");
  },
};

export const subjectService = {
  async list() {
    return api.get("/subjects");
  },

  async create(data) {
    return api.post("/subjects", data);
  },

  async update(id, data) {
    return api.patch(`/subjects/${id}`, data);
  },

  async remove(id) {
    return api.delete(`/subjects/${id}`);
  },

  async recent() {
    return api.get("/subjects/recent");
  },
};

export const searchService = {
  async global(query, options) {
    return api.get("/search", { params: { keyword: query, ...options } });
  },
};

export const notificationCategoryService = {};

export const settingsService = {
  async get() {
    return api.get("/settings");
  },

  async update(data) {
    return api.patch("/settings", data);
  },
};

export const userService = {
  async updateProfile(data) {
    return api.patch("/users/profile", data);
  },

  async requestEmailChange(newEmail, currentPassword) {
    return api.post("/users/email-change", {
      new_email: newEmail,
      current_password: currentPassword,
    });
  },

  async changePassword(currentPassword, newPassword, confirmPassword) {
    return api.post("/users/password", {
      current_password: currentPassword,
      new_password: newPassword,
      confirm_new_password: confirmPassword || newPassword,
    });
  },

  async setupTwoFactor() {
    return api.post("/users/2fa/setup");
  },

  async enableTwoFactor(code) {
    return api.post("/users/2fa/enable", { code });
  },

  async disableTwoFactor(currentPassword) {
    return api.post("/users/2fa/disable", { current_password: currentPassword });
  },

  async listSessions() {
    return api.get("/users/sessions");
  },

  async revokeSession(sessionId) {
    return api.delete(`/users/sessions/${sessionId}`);
  },

  async exportAllData() {
    return api.download("/users/me/export");
  },

  async deleteAccount(currentPassword = null) {
    return api.delete("/users/me", {
      data: currentPassword ? { current_password: currentPassword } : undefined,
    });
  },
};

export const noteService = {
  async list(params = {}) {
    return api.get("/notes", { params });
  },
  async get(id) {
    return api.get(`/notes/${id}`);
  },
  async create(payload) {
    return api.post("/notes", payload);
  },
  async update(id, data) {
    return api.patch(`/notes/${id}`, data);
  },
  async remove(id) {
    return api.delete(`/notes/${id}`);
  },
  async exportFile(id, format = "pdf") {
    return api.download(`/notes/${id}/export`, { params: { format } });
  },
};

export const mindmapService = {
  async list(params = {}) {
    return api.get("/mindmaps", { params });
  },
  async get(id) {
    return api.get(`/mindmaps/${id}`);
  },
  async create(payload) {
    return api.post("/mindmaps", payload);
  },
  async update(id, data) {
    return api.patch(`/mindmaps/${id}`, data);
  },
  async remove(id) {
    return api.delete(`/mindmaps/${id}`);
  },
  async exportFile(id, format = "svg") {
    return api.download(`/mindmaps/${id}/export`, { params: { format } });
  },
};

export const mockTestService = {
  async start(payload) {
    return api.post("/mock-tests", payload);
  },
  async list(params = {}) {
    return api.get("/mock-tests", { params });
  },
  async get(id) {
    return api.get(`/mock-tests/${id}`);
  },
  async submitAnswer(id, payload) {
    return api.post(`/mock-tests/${id}/answer`, payload);
  },
  async nextQuestion(id) {
    return api.post(`/mock-tests/${id}/next-question`);
  },
  async finish(id) {
    return api.post(`/mock-tests/${id}/finish`);
  },
  async interrupt(id) {
    return api.patch(`/mock-tests/${id}/interrupt`);
  },
  async remove(id) {
    return api.delete(`/mock-tests/${id}`);
  },
};

export const aiService = {
  async generateMindMap(payloadOrDocId) {
    const body = typeof payloadOrDocId === "object" ? payloadOrDocId : { document_id: payloadOrDocId };
    return api.post("/ai/generate/mindmap", body);
  },
  async generateNotes(payload) {
    return api.post("/ai/generate/notes", payload);
  },
  async generateMockTestQuestion(document_id, language, chat_history) {
    return api.post("/ai/mock-test/question", { document_id, language, chat_history });
  },
  async evaluateMockTestAnswer(document_id, language, user_answer, chat_history) {
    return api.post("/ai/mock-test/evaluate", { document_id, language, user_answer, chat_history });
  },
  async parseVoiceIntent(transcript, current_page) {
    return api.post("/ai/agent/intent", { transcript, current_page });
  },
};
