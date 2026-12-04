import { create } from 'zustand'
import { persist } from 'zustand/middleware'
import api, { configureAuth } from '../services/api'
import logger from '../services/logger'

const STORAGE_KEY = 'jellynouncer-auth'

// A refresh token works once, so renewals run under a lock every tab of this site shares; a tab that waited
// adopts the tokens the other tab stored. Without the Web Locks API the renewal runs directly.
function withRenewalLock(renewal) {
  return navigator.locks ? navigator.locks.request('jellynouncer-session-renewal', renewal) : renewal()
}

const useAuthStore = create(
  persist(
    (set, get) => ({
      // State
      user: null,
      accessToken: null,
      refreshToken: null,
      isAuthenticated: false,
      authRequired: false,
      // Whether this account may change things; a view-only account may only look. The API decides every request
      canChange: true,
      refreshTimer: null,

      // Stores a token pair from sign-in, setup, renewal or a password change, and schedules its renewal
      setTokens: ({ access_token, refresh_token, expires_in }, user = get().user) => {
        set({ accessToken: access_token, refreshToken: refresh_token, isAuthenticated: true, user })
        get().scheduleTokenRefresh(expires_in)
      },

      // Actions
      checkAuth: async () => {
        try {
          // Check if authentication is enabled
          const response = await api.get('/api/auth/status', { quiet: true })
          const authEnabled = response.data.auth_enabled

          set({ authRequired: authEnabled, canChange: response.data.can_change !== false })

          // If auth is not required, mark as authenticated
          if (!authEnabled) {
            set({ isAuthenticated: true })
            return true
          }

          // A refused access token is renewed by the API client before this request fails
          if (get().accessToken) {
            try {
              await api.get('/api/overview', { quiet: true })
              set({ isAuthenticated: true })
              return true
            } catch {
              // The session could not be renewed
            }
          }

          set({ isAuthenticated: false })
          return false
        } catch (error) {
          logger.warn('Auth check failed', { status: error.response?.status, message: error.message })
          // An unanswered status check grants nothing; the API still decides every request
          set({ isAuthenticated: false })
          return false
        }
      },

      // Signs in and stores the token pair; a refused or failed request is thrown, so the sign-in page can show
      // the server's reason
      login: async (username, password) => {
        const response = await api.post('/api/auth/login', { username, password })
        get().setTokens(response.data, { username })
        await get().loadRole()
      },

      // Whether the signed-in account may change things, as the server says for its token
      loadRole: async () => {
        try {
          const response = await api.get('/api/auth/status', { quiet: true })
          set({ canChange: response.data.can_change !== false })
        } catch (error) {
          logger.warn('Account role check failed', { status: error.response?.status })
        }
      },

      setupAuth: async (username, password, email) => {
        try {
          const response = await api.post('/api/auth/setup', { username, password, email })
          get().setTokens(response.data, { username })
          set({ authRequired: true })
          return true
        } catch (error) {
          logger.warn('Auth setup failed', { status: error.response?.status })
          return false
        }
      },

      logout: () => {
        const { refreshToken, refreshTimer } = get()
        if (refreshTimer) {
          clearTimeout(refreshTimer)
        }
        set({
          user: null,
          accessToken: null,
          refreshToken: null,
          isAuthenticated: false,
          refreshTimer: null
        })
        if (refreshToken) {
          // Ends the session on the server too, so its refresh token stops working
          api.post('/api/auth/logout', { refresh_token: refreshToken }).catch(error => {
            logger.warn('Server-side sign-out failed', { status: error.response?.status })
          })
        }
      },

      refreshAccessToken: async () => {
        const spent = get().refreshToken
        if (!spent) return false

        return withRenewalLock(async () => {
          // Another tab may have renewed the session while this one waited for the lock
          await useAuthStore.persist.rehydrate()
          const current = get().refreshToken
          if (!current) return false
          if (current !== spent) return true

          try {
            const response = await api.post('/api/auth/refresh', { refresh_token: current })
            get().setTokens(response.data)
            return true
          } catch (error) {
            logger.warn('Session renewal refused', { status: error.response?.status })
            get().logout()
            return false
          }
        })
      },

      scheduleTokenRefresh: (expiresIn) => {
        // Clear any existing timer
        if (get().refreshTimer) {
          clearTimeout(get().refreshTimer)
        }

        // Renew a minute before the access token expires
        const timer = setTimeout(() => {
          get().refreshAccessToken()
        }, Math.max(expiresIn - 60, 0) * 1000)

        set({ refreshTimer: timer })
      },

      updateAuthSettings: async (authEnabled, requireWebhookAuth) => {
        try {
          await api.put('/api/auth/settings', null, {
            quiet: true,
            params: {
              auth_enabled: authEnabled,
              require_webhook_auth: requireWebhookAuth
            }
          })

          set({ authRequired: authEnabled })

          // If disabling auth, mark as authenticated
          if (!authEnabled) {
            set({ isAuthenticated: true })
          }

          return true
        } catch (error) {
          logger.warn('Failed to update auth settings', { status: error.response?.status })
          return false
        }
      }
    }),
    {
      name: STORAGE_KEY,
      partialize: (state) => ({
        accessToken: state.accessToken,
        refreshToken: state.refreshToken,
        user: state.user
      })
    }
  )
)

configureAuth({
  getAccessToken: () => useAuthStore.getState().accessToken,
  renew: () => useAuthStore.getState().refreshAccessToken(),
  end: () => {
    useAuthStore.getState().logout()
    if (window.location.pathname !== '/login') {
      window.location.href = '/login'
    }
  },
})

// Another tab's sign-in, renewal or sign-out reaches this one through storage
window.addEventListener('storage', (event) => {
  if (event.key === STORAGE_KEY) {
    useAuthStore.persist.rehydrate()
  }
})

export { useAuthStore }
