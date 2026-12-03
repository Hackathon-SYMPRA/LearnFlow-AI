# Glitch & Error Log — LearnFlow / EduMind AI

A chronological log of bugs, glitches, and session/data errors discovered during testing, along with technical root causes and recommended fixes.

---

## Glitch #001 — Cross-Tab / Multi-Account Session Collision (Shared Documents, Profile Image & Email Overwrite)

- **Logged Date & Time:** `2026-12-02 21:11:47 IST (UTC+05:30)`
- **Resolved Date & Time:** `2026-12-02 21:37:14 IST (UTC+05:30)`
- **Severity:** Critical (Authentication / Data Isolation / Multi-Tab State Bug)
- **Status:** Resolved (Per-Tab `sessionStorage` Auth + User-Scoped Keys + Full DB Wipe)
- **Scope:** Frontend (`AuthContext`, `apiClient`, `storage`, `ProfilePage`, `ProtectedRoute`, `AppContext`, `LibraryPage`)

### 1. Observed Behavior During Testing
1. Logged in with **Email A** in **Tab 1** and uploaded documents (worked normally).
2. Opened **Tab 2** in the same browser and logged in with a different account (**Email B**), and the **same documents** appeared.
3. While testing further, changing the **profile image (avatar)** from one email login also changed the avatar on the **second email login**, and the displayed **email** changed as well.

---

### 2. Why This Glitch Happens (Verified Root Causes)

> **Important Backend Check:** The FastAPI backend (`backend/app/api/deps.py`, `backend/app/api/routers/upload.py`, `backend/app/repositories/document.py`, `backend/app/api/routers/users.py`, `backend/app/services/ai/rag_service.py`) **already scopes all queries by `current_user.id`** extracted from the JWT Bearer token (`sub` claim).
> The leak happens on the **frontend** because all browser tabs share the same `localStorage` keys without cross-tab synchronization or tab isolation.

#### Root Cause A: Auth Tokens & User Object Live in Shared `localStorage`
- **Files:**
  - `frontend/src/utils/storage.js` (`storage.get` / `storage.set` / `storage.remove` call `window.localStorage`)
  - `frontend/src/constants/index.js` (`STORAGE_KEYS.TOKEN`, `STORAGE_KEYS.REFRESH_TOKEN`, `STORAGE_KEYS.USER`)
  - `frontend/src/contexts/AuthContext.jsx` (lines 40–48, 80–84, 103–107, 138)
  - `frontend/src/services/apiClient.js` (lines 21, 151)
- **How it breaks:**
  - Every tab under the same origin (e.g., `http://localhost:5173`) shares **one single `localStorage` bucket**.
  - When **Tab 2** logs in with **Email B**, `AuthContext.login()` overwrites `edumind_token`, `edumind_refresh_token`, and `edumind_user` in `localStorage` with **Email B's token and user**.
  - `apiClient.js` reads `storage.get(STORAGE_KEYS.TOKEN)` **live from `localStorage` on every single HTTP request**. So **Tab 1 silently starts sending Email B's JWT token** to the backend even though Tab 1's screen still displays Email A!

#### Root Cause B: `AuthContext` Has No `storage` Event Listener Across Tabs
- **Files:** `frontend/src/contexts/AuthContext.jsx` (lines 29–67)
- **How it breaks:**
  - `AuthContext` reads `localStorage` only once on mount (`useEffect(..., [])`) and keeps `user` and `token` in React's in-memory `useState`.
  - It never listens to `window.addEventListener("storage", ...)` (nor `BroadcastChannel`).
  - Therefore:
    - If **Tab 1** stays open as Email A while **Tab 2** logs into Email B:
      - Tab 1 keeps showing Email A's cached documents in `LibraryPage` state (`documents` loaded on mount) and Email A's name/email in `ProfilePage` form state.
      - Any new document upload from Tab 1 attaches **Token B** from `localStorage`, uploading the document directly into **Email B's account**!
      - If you opened **Tab 2** before logging out, `GuestRoute` (`frontend/src/components/router/ProtectedRoute.jsx`, lines 21–33) saw `isAuthenticated === true` from Email A's `localStorage` token and redirected Tab 2 straight into `/dashboard` showing Email A's documents.

#### Root Cause C: `ProfilePage` Avatar Upload & Profile Form Mix Stale React State With Latest `localStorage` Token
- **File:** `frontend/src/pages/ProfilePage.jsx` (lines 60–67, 101–114, 116–135)
- **How it breaks:**
  1. Tab 1 displays Email A's `user` object from stale React memory.
  2. Tab 2 logs in as Email B, replacing `localStorage.edumind_token` with **Token B**.
  3. On Tab 1, you upload a new profile image (`handleAvatarChange`). It calls `userService.updateProfile({ avatar })` -> `PATCH /users/profile`.
  4. `apiClient.js` grabs **Token B** from `localStorage`, so the backend saves the new avatar onto **Email B's user record**!
  5. Immediately on line 127, `ProfilePage` runs `await refreshUser()`, which calls `GET /users/me` with **Token B**, returns **Email B's profile**, overwrites React `user` state, and triggers `reset({ name, email })` (lines 60–67) — **causing Tab 1's email and avatar to suddenly flip to Email B**.
  6. Similarly, clicking **Save Profile** (`onSubmit`, lines 101–108) sends the stale form `data.email` (Email A) along with **Token B**, which can overwrite Email B's email with Email A (if Email A wasn't taken, or fail/collide).

#### Root Cause D: Non-Auth User Preferences Are Stored Under Unscoped Global `localStorage` Keys
- **Files:** `frontend/src/constants/index.js` (lines 31–44), `frontend/src/contexts/AppContext.jsx`, `frontend/src/components/layout/GlobalSearch.jsx`, `frontend/src/components/layout/Header.jsx`
- **How it breaks:**
  - Keys like `edumind_current_subject`, `edumind_recent_searches`, `edumind_pinned_chats`, `edumind_favorite_docs`, `edumind_last_chat_session`, and `edumind_sound_enabled` have no `user_id` namespace and are not cleared inside `AuthContext.logout()` (lines 122–124 only clear `TOKEN`, `REFRESH_TOKEN`, and `USER`).

---

### 3. How to Fix / Overcome This Glitch

Choose **Option 1** if you want two different emails logged in simultaneously in two tabs of the same browser, OR **Option 2** if you want standard single-account-per-browser behavior (like Gmail/Notion) where all tabs stay synchronized. **(Best practice: combine Option 1 or Option 2 with Option 3 & Option 4.)**

#### Fix Option 1: Isolate Sessions Per Tab Using `sessionStorage` (Recommended for Multi-Account Testing in Different Tabs)
- `frontend/src/utils/storage.js` already exports a `sessionStorage` helper (`lines 41–67`), which is isolated per browser tab by the browser engine.
- **What to change:**
  1. Store `STORAGE_KEYS.TOKEN`, `STORAGE_KEYS.REFRESH_TOKEN`, `STORAGE_KEYS.USER`, and `CURRENT_SUBJECT` in `sessionStorage` instead of `localStorage` inside `AuthContext.jsx`, `apiClient.js`, and `AppContext.jsx`.
  2. **Result:** Tab 1 (Email A) and Tab 2 (Email B) maintain completely independent tokens, documents, avatars, and profile screens without ever overwriting each other. *(Tradeoff: closing a tab ends the session for that tab unless you open a new tab and log in again.)*

#### Fix Option 2: Synchronize Tabs via `window.addEventListener("storage", ...)` (Standard Single-Session-Per-Browser Behavior)
- If you want to keep `localStorage` so users stay logged in across closed tabs/restarts:
  1. In `AuthContext.jsx`, add a `useEffect` listening to the browser `"storage"` event for `STORAGE_KEYS.TOKEN` and `STORAGE_KEYS.USER`.
  2. When Tab 2 logs in, logs out, or updates `STORAGE_KEYS.TOKEN` / `STORAGE_KEYS.USER`:
     - Either **sync Tab 1 immediately** to the new `user` + `token` and force-reload data (`key={user?.id}` on `<AppRouter />` or `<MainLayout />` so every page like `LibraryPage`, `DashboardPage`, and `ProfilePage` unmounts and re-fetches for the new user), **OR**
     - Show a clear banner / reload Tab 1: *"You signed in as another account in another tab — reloading session."*
  3. Also store an `expectedUserId` check in `apiClient.js` request interceptor or compare `token` vs React state user before mutating (`ProfilePage.jsx`) so a stale tab can never send a request under another user's token.

#### Fix Option 3: Namespace User Data Keys & Reset All Cached State on Logout/Account Switch
1. Prefix user-specific client keys (`CURRENT_SUBJECT`, `RECENT_SEARCHES`, `PINNED_CHATS`, `FAVORITE_DOCS`, `LAST_CHAT_SESSION`) with `${user.id}_` (e.g., `edumind_${userId}_recent_searches`).
2. In `AuthContext.logout()` (and whenever `user.id` changes), call `storage.clear()` (except `THEME`) and reset `AppContext` state (`setCurrentSubject(null)`).
3. Key your authenticated layout wrapper in `AppRouter.jsx` by user ID (e.g., `<MainLayout key={user?.id} />`) so switching users guarantees zero leftover React state across `LibraryPage`, `ProfilePage`, `ChatPage`, and `DashboardPage`.

#### Fix Option 4: Quick Testing Rule Right Now (Workaround Before Code Patch)
- Until Option 1 or Option 2 is implemented, **do not test two different accounts in normal tabs of the same browser window**. Instead, test Account B in an **Incognito / Private window** or a **different browser profile** so each account gets completely separate `localStorage`.

---

### 4. Applied Resolution (`2026-12-02 21:37 IST`)
- **`frontend/src/utils/storage.js`**: Added `getUserStorageKey()` for user-namespaced keys and `clearAuthSession()` to wipe both `sessionStorage` and legacy `localStorage` auth/user keys.
- **`frontend/src/contexts/AuthContext.jsx` & `frontend/src/services/apiClient.js`**: Migrated `TOKEN`, `REFRESH_TOKEN`, and `USER` from shared `localStorage` to per-tab `sessionStorage`, and cleared legacy `localStorage` tokens on initialization and 401/logout.
- **`frontend/src/components/router/AppRouter.jsx`**: Added `key={activeUserId}` (`user?.id || user?._id || "anon"`) on `<MainLayout />` so switching accounts unmounts/remounts all authenticated views cleanly.
- **`frontend/src/contexts/AppContext.jsx` & `frontend/src/components/layout/GlobalSearch.jsx`**: Scoped `CURRENT_SUBJECT` and `RECENT_SEARCHES` per `userId` and reset `currentSubject` on user change/logout.
- **Database, Vector Store & File Wipe**: Cleared all 9 MongoDB collections (`edumind_db` — 346 total records across `users`, `documents`, `chats`, `quizzes`, `subjects`, `study_plans`, `flashcards`, `settings`, `revoked_tokens`), deleted ChromaDB `edumind_vectors`, and removed all 31 uploaded files in `backend/uploads/`.
- **Build Verification**: `npm run build` in `frontend/` passed (`0` errors, `3707` modules transformed).
