/**
 * Client-Side Logging Service for Jellynouncer Web Interface
 * 
 * This module provides comprehensive logging for the React frontend with:
 * - Multiple log levels (debug, info, warn, error)
 * - Session tracking with unique IDs
 * - Batched log sending to reduce server load
 * - Local storage fallback for offline scenarios
 * - Automatic environment detection
 * - Performance monitoring
 * 
 * All logs are sent to the backend API, which writes them to the page log,
 * jellynouncer-client.log, apart from the server's own logs.
 */

import log from 'loglevel';

// Configuration
const LOG_BATCH_SIZE = 20; // Number of logs to batch before sending
const LOG_BATCH_INTERVAL = 5000; // Send logs every 5 seconds
const MAX_STORED_LOGS = 100; // Maximum logs to store in localStorage
const LOG_STORAGE_KEY = 'jellynouncer_pending_logs_redacted';
// Entries stored under this key may hold unredacted secrets; they are deleted unsent.
const UNREDACTED_LOG_STORAGE_KEY = 'jellynouncer_pending_logs';
const SESSION_ID_KEY = 'jellynouncer_session_id';
const REDACTED = '[redacted]';
// What one report to the server may hold: at most this many entries, each at most this many bytes serialized, a
// little under the server's 8192
export const MAX_REPORT_ENTRIES = 100;
export const MAX_ENTRY_BYTES = 8000;
// The most entries kept waiting while the server cannot be reached; the oldest go first
const MAX_QUEUED_LOGS = 500;
const CUT_MARK = ' [cut]';
const encoder = new TextEncoder();
const sizeOf = (entry) => encoder.encode(JSON.stringify(entry)).length;

// The entry, cut to fit in MAX_ENTRY_BYTES: its page address and browser shortened, its metadata replaced by a note
// when they do not fit beside the message, and then the end of its message cut, keeping the start, which says what
// happened
export function fitEntry(entry) {
  let fitted = {
    ...entry,
    url: String(entry.url ?? '').slice(0, 2048),
    userAgent: entry.userAgent == null ? entry.userAgent : String(entry.userAgent).slice(0, 512),
  };
  if (sizeOf(fitted) > MAX_ENTRY_BYTES) {
    fitted = { ...fitted, metadata: { omitted: 'too large to send' } };
  }
  // Removing a character removes at least a byte of the serialized entry, so one cut is enough
  const over = sizeOf(fitted) - MAX_ENTRY_BYTES;
  if (over > 0) {
    const message = String(fitted.message ?? '');
    fitted = { ...fitted, message: message.slice(0, Math.max(0, message.length - over - CUT_MARK.length)) + CUT_MARK };
  }
  return fitted;
}

// Keys whose values never leave the browser: passwords, tokens, secrets, API keys, PINs, credentials,
// cookies, authorization headers and Discord webhook URLs.
export function isSecretKey(key) {
  return /passw|passphrase|token|secret|authori[sz]ation|api[-_]?key|credential|cookie|discord_webhook|webhook_?url/i
    .test(key)
    || /(^|[-_])pin$/i.test(key) || /[a-z]Pin$/.test(key);
}

// JSON.stringify replacer that replaces every value stored under a secret key, and the body, parameters and
// headers of an axios request config (an axios error's toJSON includes its request config). An Error becomes
// its name, message and stack.
export function redactSecrets(key, value) {
  if (value instanceof Error) {
    return { name: value.name, message: value.message, stack: value.stack };
  }
  if (!key) {
    return value;
  }
  if (isSecretKey(key)) {
    return REDACTED;
  }
  const holder = this;
  const isRequestConfig = holder !== null && typeof holder === 'object'
    && 'method' in holder && 'url' in holder && 'headers' in holder;
  return isRequestConfig && ['data', 'params', 'headers'].includes(key) ? REDACTED : value;
}

class ClientLogger {
  constructor() {
    this.logQueue = [];
    this.sessionId = this.getOrCreateSessionId();
    this.isOnline = navigator.onLine;
    this.batchTimer = null;
    this.isSending = false;
    this.configLogLevel = null;
    
    // Default to 'info', will be updated from backend config
    const urlParams = new URLSearchParams(window.location.search);
    const debugParam = urlParams.get('debug');
    
    // Check for debug mode from various sources
    if (debugParam === 'true' || localStorage.getItem('debug_mode') === 'true') {
      log.setLevel('debug');
      console.log('[Logger] Debug mode enabled via URL parameter or localStorage');
    } else {
      log.setLevel('info'); // Default to info, will update from config
    }
    
    // Fetch actual log level from backend configuration
    this.fetchLogLevel()
    
    // Store original methods
    this.originalMethods = {
      debug: log.debug.bind(log),
      info: log.info.bind(log),
      warn: log.warn.bind(log),
      error: log.error.bind(log)
    };
    
    // Override loglevel methods to intercept logs
    this.setupInterceptors();
    
    // Setup event listeners
    this.setupEventListeners();
    
    // Load any pending logs from localStorage
    this.loadPendingLogs();
    
    // Start batch timer
    this.startBatchTimer();
    
    // Log initialization
    this.info('Client logger initialized', {
      sessionId: this.sessionId,
      logLevel: log.getLevel(),
      environment: import.meta.env.MODE,
      userAgent: navigator.userAgent,
      screen: {
        width: window.screen.width,
        height: window.screen.height,
        pixelRatio: window.devicePixelRatio
      }
    });
  }
  
  async fetchLogLevel() {
    try {
      // Try to get log level from backend config
      const response = await fetch('/api/config');
      if (response.ok) {
        const config = await response.json();
        const backendLogLevel = config?.server?.log_level?.toLowerCase();
        
        if (backendLogLevel && this.configLogLevel !== backendLogLevel) {
          this.configLogLevel = backendLogLevel;
          
          // Map backend log levels to loglevel library levels
          const levelMap = {
            'debug': 'debug',
            'info': 'info',
            'warning': 'warn',
            'warn': 'warn',
            'error': 'error'
          };
          
          const mappedLevel = levelMap[backendLogLevel] || 'info';
          
          // Only update if not in debug mode from URL/localStorage
          const urlParams = new URLSearchParams(window.location.search);
          const debugParam = urlParams.get('debug');
          if (debugParam !== 'true' && localStorage.getItem('debug_mode') !== 'true') {
            log.setLevel(mappedLevel);
            this.originalMethods.info(`[Logger] Log level updated from backend config: ${mappedLevel}`);
          }
        }
      }
    } catch (error) {
      // Silently fail, use default log level
      this.originalMethods.debug('[Logger] Could not fetch backend log level:', error);
    }
  }
  
  getOrCreateSessionId() {
    let sessionId = sessionStorage.getItem(SESSION_ID_KEY);
    if (!sessionId) {
      // Generate unique session ID
      sessionId = `${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
      sessionStorage.setItem(SESSION_ID_KEY, sessionId);
    }
    return sessionId;
  }
  
  setupInterceptors() {
    // loglevel builds a method through methodFactory only for the levels it enables, and rebuilds them on
    // every setLevel, so an entry is queued for the server only when it is at or above the active level.
    const consoleFactory = log.methodFactory;
    log.methodFactory = (methodName, logLevel, loggerName) => {
      const writeToConsole = consoleFactory(methodName, logLevel, loggerName);
      return (...args) => {
        writeToConsole(...args);
        this.addToQueue(methodName, args);
      };
    };
    log.rebuild();
  }
  
  setupEventListeners() {
    // Monitor online/offline status
    window.addEventListener('online', () => {
      this.isOnline = true;
      this.originalMethods.info('Connection restored');
      this.flushLogs(); // Send any pending logs
    });
    
    window.addEventListener('offline', () => {
      this.isOnline = false;
      this.originalMethods.warn('Connection lost - logs will be queued');
    });
    
    // Send logs before page unload
    window.addEventListener('beforeunload', () => {
      this.flushLogs(true); // Force synchronous send
    });
    
    // Monitor page visibility
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) {
        this.originalMethods.debug('Page hidden - flushing logs');
        this.flushLogs();
      } else {
        this.originalMethods.debug('Page visible');
      }
    });
    
    // Global error handler
    window.addEventListener('error', (event) => {
      this.error('Uncaught error', {
        message: event.message,
        filename: event.filename,
        line: event.lineno,
        column: event.colno,
        stack: event.error?.stack
      });
    });
    
    // Promise rejection handler
    window.addEventListener('unhandledrejection', (event) => {
      this.error('Unhandled promise rejection', {
        reason: event.reason,
        promise: event.promise
      });
    });
  }
  
  addToQueue(level, args) {
    // Format log entry
    const logEntry = {
      timestamp: new Date().toISOString(),
      level: level.toUpperCase(),
      sessionId: this.sessionId,
      url: window.location.origin + window.location.pathname,
      message: this.formatMessage(args),
      metadata: this.extractMetadata(args),
      userAgent: navigator.userAgent
    };
    
    this.logQueue.push(logEntry);
    if (this.logQueue.length > MAX_QUEUED_LOGS) {
      this.logQueue.splice(0, this.logQueue.length - MAX_QUEUED_LOGS);
    }

    // Check if we should send immediately
    if (this.logQueue.length >= LOG_BATCH_SIZE) {
      this.flushLogs();
    }
  }
  
  formatMessage(args) {
    // Convert arguments to string message, with secret values redacted
    return args.map(arg => {
      if (typeof arg === 'object') {
        try {
          return JSON.stringify(arg, redactSecrets, 2);
        } catch {
          return String(arg);
        }
      }
      return String(arg);
    }).join(' ');
  }

  extractMetadata(args) {
    // The last argument, when it is a plain object, is the entry's metadata, with secret values redacted
    const last = args[args.length - 1];
    if (typeof last !== 'object' || last === null || Array.isArray(last)) {
      return {};
    }
    try {
      return JSON.parse(JSON.stringify(last, redactSecrets));
    } catch {
      return {};
    }
  }
  
  startBatchTimer() {
    this.batchTimer = setInterval(() => {
      if (this.logQueue.length > 0) {
        this.flushLogs();
      }
    }, LOG_BATCH_INTERVAL);
  }
  
  loadPendingLogs() {
    try {
      localStorage.removeItem(UNREDACTED_LOG_STORAGE_KEY);
      const stored = localStorage.getItem(LOG_STORAGE_KEY);
      if (stored) {
        const pendingLogs = JSON.parse(stored);
        this.logQueue = [...pendingLogs, ...this.logQueue];
        localStorage.removeItem(LOG_STORAGE_KEY);
        this.originalMethods.debug(`Loaded ${pendingLogs.length} pending logs from storage`);
      }
    } catch (e) {
      console.error('Failed to load pending logs:', e);
    }
  }
  
  savePendingLogs() {
    try {
      if (this.logQueue.length > 0) {
        // Limit stored logs to prevent localStorage overflow
        const logsToStore = this.logQueue.slice(-MAX_STORED_LOGS);
        localStorage.setItem(LOG_STORAGE_KEY, JSON.stringify(logsToStore));
      }
    } catch (e) {
      console.error('Failed to save pending logs:', e);
    }
  }
  
  async flushLogs(synchronous = false) {
    if (this.isSending || this.logQueue.length === 0) {
      return;
    }
    
    if (!this.isOnline) {
      this.savePendingLogs();
      return;
    }
    
    // One report of at most MAX_REPORT_ENTRIES entries, each cut to fit; the batch timer sends the rest
    this.isSending = true;
    const logsToSend = this.logQueue.slice(0, MAX_REPORT_ENTRIES).map(fitEntry);
    this.logQueue = this.logQueue.slice(MAX_REPORT_ENTRIES);
    const report = () => JSON.stringify({
      logs: logsToSend,
      sessionId: this.sessionId,
      timestamp: new Date().toISOString()
    });

    try {
      if (synchronous) {
        // Use sendBeacon for synchronous sending on page unload
        const blob = new Blob([report()], { type: 'application/json' });

        if (navigator.sendBeacon) {
          navigator.sendBeacon('/api/logs/client', blob);
        } else {
          // Fallback to synchronous XHR (deprecated but works)
          const xhr = new XMLHttpRequest();
          xhr.open('POST', '/api/logs/client', false);
          xhr.setRequestHeader('Content-Type', 'application/json');
          xhr.send(report());
        }
      } else {
        const response = await fetch('/api/logs/client', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
          },
          body: report()
        });
        if (response.status === 413 || response.status === 422) {
          // Refused as too large or malformed, so sending it again would be refused again
          console.error(`The server refused ${logsToSend.length} log entries with ${response.status}; they are dropped`);
        } else if (!response.ok) {
          throw new Error(`Failed to send logs: ${response.status}`);
        }
      }

    } catch (error) {
      // Kept to send again, newest last, within MAX_QUEUED_LOGS
      this.logQueue = [...logsToSend, ...this.logQueue].slice(-MAX_QUEUED_LOGS);
      this.savePendingLogs();
      console.error('Failed to send logs to server:', error);
    } finally {
      this.isSending = false;
    }
  }
  
  // Public methods matching loglevel API
  debug(...args) {
    log.debug(...args);
  }
  
  info(...args) {
    log.info(...args);
  }
  
  warn(...args) {
    log.warn(...args);
  }
  
  error(...args) {
    log.error(...args);
  }
  
  // Additional utility methods
  setLevel(level) {
    log.setLevel(level);
    this.info(`Log level changed to: ${level}`);
  }
  
  getLevel() {
    return log.getLevel();
  }
  
  // Performance monitoring
  startTimer(label) {
    const startTime = performance.now();
    return {
      end: (metadata = {}) => {
        const duration = performance.now() - startTime;
        this.debug(`Performance: ${label}`, {
          duration: `${duration.toFixed(2)}ms`,
          ...metadata
        });
        return duration;
      }
    };
  }
  
  // Component lifecycle logging
  logComponentMount(componentName, props = {}) {
    this.debug(`Component mounted: ${componentName}`, { props });
  }
  
  logComponentUnmount(componentName) {
    this.debug(`Component unmounted: ${componentName}`);
  }
  
  logComponentError(componentName, error, errorInfo) {
    this.error(`Component error: ${componentName}`, {
      error: error.toString(),
      stack: error.stack,
      componentStack: errorInfo?.componentStack
    });
  }
  
  // API call logging
  logApiCall(method, url, data = null) {
    this.debug(`API call: ${method} ${url}`, { data });
  }
  
  logApiResponse(method, url, status, duration) {
    const level = status >= 400 ? 'error' : 'debug';
    this[level](`API response: ${method} ${url}`, {
      status,
      duration: `${duration.toFixed(2)}ms`
    });
  }
  
  // User action logging
  logUserAction(action, details = {}) {
    this.info(`User action: ${action}`, details);
  }
  
  // Clean up
  destroy() {
    if (this.batchTimer) {
      clearInterval(this.batchTimer);
    }
    this.flushLogs(true);
  }
}

// Create singleton instance
const logger = new ClientLogger();

/**
 * @typedef {Object} Logger
 * @property {function(...any): void} debug - Log debug messages
 * @property {function(...any): void} info - Log info messages
 * @property {function(...any): void} warn - Log warning messages
 * @property {function(...any): void} error - Log error messages
 * @property {function(string): Object} startTimer - Start a performance timer
 * @property {function(string): void} setLevel - Set the log level
 * @property {function(): string} getLevel - Get current log level
 * @property {function(string, Object=): void} logComponentMount - Log component mount
 * @property {function(string): void} logComponentUnmount - Log component unmount
 * @property {function(string, Error, Object=): void} logComponentError - Log component error
 * @property {function(string, string, any=): void} logApiCall - Log API call
 * @property {function(string, string, number, number): void} logApiResponse - Log API response
 * @property {function(string, Object=): void} logUserAction - Log user action
 * @property {function(): void} destroy - Clean up logger
 */

// Expose debug control functions for browser console
if (typeof window !== 'undefined') {
  window.logger = logger;
  
  // Global function to enable/disable debug mode
  window.setDebugMode = (enabled) => {
    if (enabled) {
      localStorage.setItem('debug_mode', 'true');
      log.setLevel('debug');
      logger.info('[Logger] Debug mode enabled via console');
    } else {
      localStorage.removeItem('debug_mode');
      // Restore to config level or info
      log.setLevel(logger.configLogLevel || 'info');
      logger.info('[Logger] Debug mode disabled via console');
    }
    return `Debug mode ${enabled ? 'enabled' : 'disabled'}. Refresh page to see full effect.`;
  };
  
  // Helper to check current debug status
  window.getDebugStatus = () => {
    return {
      currentLevel: log.getLevel(),
      configLevel: logger.configLogLevel,
      debugModeEnabled: localStorage.getItem('debug_mode') === 'true',
      urlDebug: new URLSearchParams(window.location.search).get('debug') === 'true'
    };
  };
  
  console.log('%c[Jellynouncer Debug Console]', 'color: #9333ea; font-weight: bold; font-size: 14px');
  console.log('%cDebug commands available:', 'color: #6b7280; font-weight: bold');
  console.log('  setDebugMode(true)  - Enable debug logging');
  console.log('  setDebugMode(false) - Disable debug logging');
  console.log('  getDebugStatus()    - Check current debug settings');
  console.log('  logger              - Access logger instance directly');
}

// Export both the logger instance and the log object for compatibility
/**
 * @type {ClientLogger & Logger}
 * Logger instance with all logging methods:
 * - debug(...args) - Log debug level messages
 * - info(...args) - Log info level messages
 * - warn(...args) - Log warning level messages
 * - error(...args) - Log error level messages
 * - startTimer(label) - Start a performance timer
 * - And more utility methods...
 */
export default logger;
export { log };