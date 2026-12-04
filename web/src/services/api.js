import axios from 'axios'
import toast from 'react-hot-toast'
import logger from './logger'

// The one HTTP client for the web API. Requests go to the origin that served the page (or VITE_API_URL), so
// the interface works behind a reverse proxy, and carry the signed-in user's access token. A request made
// with { quiet: true } shows no error toast; its caller reports the error itself.
const api = axios.create({
  baseURL: import.meta.env.VITE_API_URL || '',
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json',
  },
  // Arrays go out as repeated keys (components=a&components=b), the form FastAPI reads into a list
  paramsSerializer: { indexes: null },
})

// Supplied by the auth store: the current access token, a renewal that resolves to whether it worked, and the
// end of the session when renewal fails.
const auth = {
  getAccessToken: () => null,
  renew: async () => false,
  end: () => {},
}

export function configureAuth(handlers) {
  Object.assign(auth, handlers)
}

// A 401 from these refuses the credentials themselves, so renewing the session cannot help.
const SESSION_ENDPOINTS = ['/api/auth/login', '/api/auth/refresh', '/api/auth/logout', '/api/auth/setup',
  '/api/auth/status']

// Requests refused with 401 at the same time wait for one renewal
let renewal = null
function renewOnce() {
  if (!renewal) {
    renewal = Promise.resolve()
      .then(() => auth.renew())
      .finally(() => {
        renewal = null
      })
  }
  return renewal
}

// The message of an error response: FastAPI's detail string, or each validation error's message
export function errorMessage(data) {
  const detail = data?.detail ?? data?.message
  if (Array.isArray(detail)) {
    return detail.map(item => item?.msg || String(item)).join('; ')
  }
  return typeof detail === 'string' && detail ? detail : 'An error occurred'
}

const requestTimings = new Map()

function elapsed(requestId) {
  if (!requestId || !requestTimings.has(requestId)) {
    return 0
  }
  const duration = performance.now() - requestTimings.get(requestId)
  requestTimings.delete(requestId)
  return duration
}

api.interceptors.request.use(
  (config) => {
    const requestId = `${Date.now()}-${Math.random().toString(36).slice(2, 11)}`
    config.requestId = requestId
    requestTimings.set(requestId, performance.now())

    const token = auth.getAccessToken()
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }

    // Method, path and parameter names only: bodies, parameter values and headers carry passwords and tokens
    logger.debug(`API Request: ${config.method?.toUpperCase()} ${config.url}`, {
      paramNames: Object.keys(config.params || {}),
      requestId
    })

    // Add timestamp to prevent caching
    if (config.method === 'get') {
      config.params = {
        ...config.params,
        _t: Date.now(),
      }
    }
    return config
  },
  (error) => {
    logger.error('API Request Error', {
      message: error.message,
      stack: error.stack
    })
    return Promise.reject(error)
  }
)

api.interceptors.response.use(
  (response) => {
    logger.debug(`API Response: ${response.config.method?.toUpperCase()} ${response.config.url}`, {
      status: response.status,
      statusText: response.statusText,
      duration: `${elapsed(response.config.requestId).toFixed(2)}ms`,
      requestId: response.config.requestId,
      dataSize: JSON.stringify(response.data ?? null).length
    })
    return response
  },
  async (error) => {
    const request = error.config
    const url = request?.url || ''
    const duration = elapsed(request?.requestId)
    const sessionEndpoint = SESSION_ENDPOINTS.some(path => url.startsWith(path))

    if (error.response?.status === 401 && request && !request._retried && !sessionEndpoint) {
      request._retried = true
      logger.info('Access token refused, renewing the session', { url })
      if (await renewOnce()) {
        // The request interceptor attaches the renewed access token
        return api(request)
      }
      logger.warn('Session renewal failed, signing out')
      auth.end()
      return Promise.reject(error)
    }

    const details = {
      method: request?.method,
      url,
      status: error.response?.status,
      statusText: error.response?.statusText,
      duration: `${duration.toFixed(2)}ms`,
      requestId: request?.requestId,
      message: error.message,
      responseData: error.response?.data
    }
    const showToast = !request?.quiet && !sessionEndpoint

    if (error.response) {
      if (error.response.status >= 500) {
        logger.error(`API Server Error: ${request?.method?.toUpperCase()} ${url}`, details)
      } else {
        logger.warn(`API Client Error: ${request?.method?.toUpperCase()} ${url}`, details)
      }
      if (showToast) {
        toast.error(errorMessage(error.response.data))
      }
    } else if (error.request) {
      logger.error('API Network Error - No response received', details)
      if (showToast) {
        toast.error('No response from server. Please check your connection.')
      }
    } else {
      logger.error('API Unexpected Error', {
        ...details,
        stack: error.stack
      })
      if (showToast) {
        toast.error('An unexpected error occurred')
      }
    }

    return Promise.reject(error)
  }
)

export default api

const withApiPrefix = (path) => `/api${path}`

// Convenience methods for common API calls; get, post, put and delete take paths below /api
export const apiService = {
  get: (path, config) => api.get(withApiPrefix(path), config),
  post: (path, data, config) => api.post(withApiPrefix(path), data, config),
  put: (path, data, config) => api.put(withApiPrefix(path), data, config),
  delete: (path, config) => api.delete(withApiPrefix(path), config),

  // Auth
  checkAuthStatus: () => api.get('/api/auth/status'),
  login: (username, password) => api.post('/api/auth/login', { username, password }),
  setupAuth: (username, password, email) => api.post('/api/auth/setup', { username, password, email }),
  updateAuthSettings: (authEnabled, requireWebhookAuth) =>
    api.put('/api/auth/settings', null, { params: { auth_enabled: authEnabled, require_webhook_auth: requireWebhookAuth } }),

  // Overview
  getOverview: () => api.get('/api/overview'),
  refreshOverview: () => api.post('/api/overview/refresh'),

  // Config
  getConfig: () => api.get('/api/config'),
  getConfigEnvironment: () => api.get('/api/config/environment'),
  updateConfig: (section, key, value) => api.put('/api/config', { section, key, value }),

  // Templates
  getTemplates: () => api.get('/api/templates'),
  getTemplate: (name) => api.get(`/api/templates/${name}`),
  updateTemplate: (name, content) => api.put(`/api/templates/${name}`, { name, content }),
  restoreTemplate: (name) => api.post(`/api/templates/${name}/restore`),

  // Logs
  getLogs: (params) => api.post('/api/logs', params),
  getRawLogs: (params) => api.post('/api/logs/raw', params),
  getLogFiles: () => api.get('/api/logs/files'),

  // Health
  healthCheck: () => api.get('/api/health'),

  // Notifications
  getNotifications: (params) => api.get('/api/notifications', { params }),
}
