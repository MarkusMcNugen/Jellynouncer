import { useState, useMemo, useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { apiService } from '../services/api'
import { IconDuotone, IconSolid } from '../components/FontAwesomeIcon'
import { parseLogText, filterLogs, withContentKeys, getLogStatistics, exportLogs, LOG_LEVEL_COLORS } from '../utils/logParser'
import logger from '../services/logger'

// The filter controls share the field look but size to their content, so they sit side by side
const controlClasses =
  'rounded-md border-gray-300 bg-white text-gray-900 shadow-xs focus:border-purple-500 focus:ring-purple-500 sm:text-sm ' +
  'dark:border-gray-600 dark:bg-gray-700 dark:text-white'

const LEVELS = [
  ['', 'All levels'],
  ['DEBUG', 'Debug'],
  ['INFO', 'Info'],
  ['WARNING', 'Warning'],
  ['ERROR', 'Error'],
  ['CRITICAL', 'Critical'],
]

const LEVEL_NAMES = Object.fromEntries(LEVELS.filter(([value]) => value))

// "1 line", "2 lines"
const count = (number, word) => `${number.toLocaleString()} ${word}${number === 1 ? '' : 's'}`

// A log message as text, which React escapes, with every match of the search term marked; its line breaks show
// through the pre-wrap of the span it is in. Each mark is keyed by where its text starts in the message.
const LogMessage = ({ message, search }) => {
  const text = message.replace(/\r\n?/g, '\n')
  if (!search) {
    return text
  }
  const pattern = new RegExp(`(${search.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})`, 'gi')
  const parts = []
  let offset = 0
  text.split(pattern).forEach((part, position) => {
    if (part) {
      parts.push(
        position % 2 === 1 ? (
          <mark key={offset} className="rounded-sm bg-yellow-200 text-gray-900 dark:bg-yellow-500/40 dark:text-yellow-100">
            {part}
          </mark>
        ) : (
          part
        ),
      )
    }
    offset += part.length
  })
  return parts
}

const buttonClasses =
  'inline-flex items-center gap-2 rounded-md border border-gray-300 bg-white px-3 py-2 text-sm font-medium text-gray-700 ' +
  'hover:bg-gray-50 disabled:opacity-50 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-200 dark:hover:bg-gray-600'

const Logs = () => {
  const [logFile, setLogFile] = useState('jellynouncer.log')
  const [lines, setLines] = useState(500)
  const [availableLogFiles, setAvailableLogFiles] = useState([])
  const [level, setLevel] = useState('')
  const [component, setComponent] = useState('')
  const [search, setSearch] = useState('')
  const [autoRefresh, setAutoRefresh] = useState(false)
  const [exportOpen, setExportOpen] = useState(false)

  useEffect(() => {
    apiService.getLogFiles()
      .then((response) => {
        const files = response.data?.files || []
        setAvailableLogFiles(files)
        if (files.length > 0) {
          setLogFile((current) => (files.some((file) => file.name === current) ? current : files[0].name))
        }
      })
      .catch((err) => {
        logger.error('[Logs] Failed to fetch the log file list', { message: err.message })
      })
  }, [])

  const { data: logsResponse, refetch, isLoading, isFetching, error: queryError } = useQuery({
    queryKey: ['logs', logFile, lines, level, component, search],
    queryFn: async () => {
      try {
        return await apiService.getRawLogs({
          file: logFile,
          lines,
          level: level || undefined,
          component: component || undefined,
          search: search || undefined,
        })
      } catch (err) {
        const detail = err.response?.data?.detail
        if (Array.isArray(detail) && detail.length > 0) {
          throw new Error(detail[0].msg || 'The request was not valid', { cause: err })
        }
        if (typeof detail === 'string') {
          throw new Error(detail, { cause: err })
        }
        throw err
      }
    },
    refetchInterval: autoRefresh ? 5000 : false,
  })

  // Newest entries first
  const { entries, stats } = useMemo(() => {
    const data = logsResponse?.data
    if (!data) {
      return { entries: [], stats: { total: 0, byLevel: {}, recentErrors: [] } }
    }
    const text = typeof data === 'string' ? data : data.content || ''
    const filtered = withContentKeys(filterLogs(parseLogText(text), { level, component, search }))
    return { entries: filtered.slice().reverse(), stats: getLogStatistics(filtered) }
  }, [logsResponse, level, component, search])

  const handleExport = (format) => {
    setExportOpen(false)
    const blob = new Blob([exportLogs(entries, format)], { type: 'text/plain' })
    const url = URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = `jellynouncer-logs-${new Date().toISOString()}.${format}`
    link.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="flex h-full flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold text-gray-900 dark:text-white">Logs</h1>
        <div className="flex items-center gap-3">
          <label className="flex items-center gap-2 text-sm text-gray-700 dark:text-gray-300">
            <input
              type="checkbox"
              checked={autoRefresh}
              onChange={(e) => setAutoRefresh(e.target.checked)}
              className="rounded-sm border-gray-300 text-purple-600 focus:ring-purple-500 dark:border-gray-600 dark:bg-gray-700"
            />
            Refresh every 5 seconds
          </label>
          <button onClick={() => refetch()} className={buttonClasses} disabled={isFetching} title="Refresh now">
            <IconDuotone icon="arrows-rotate" spin={isFetching} />
            Refresh
          </button>
        </div>
      </div>

      <div className="flex flex-wrap gap-3">
        <select className={`${controlClasses}`} value={logFile} onChange={(e) => setLogFile(e.target.value)}
          aria-label="Log file">
          {availableLogFiles.length > 0 ? (
            availableLogFiles.map((file) => (
              <option key={file.name} value={file.name}>{file.name} ({file.size_readable})</option>
            ))
          ) : (
            <option value="jellynouncer.log">jellynouncer.log</option>
          )}
        </select>
        <select className={`${controlClasses}`} value={level} onChange={(e) => setLevel(e.target.value)}
          aria-label="Level">
          {LEVELS.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </select>
        <input
          type="text"
          className={`${controlClasses} w-56`}
          placeholder="Part, for example webhook"
          value={component}
          onChange={(e) => setComponent(e.target.value)}
          aria-label="Part of Jellynouncer"
        />
        <div className="relative min-w-56 flex-1">
          <IconSolid icon="magnifying-glass" className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
          <input
            type="text"
            className={`${controlClasses} w-full pl-9`}
            placeholder="Search the log"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            aria-label="Search the log"
          />
        </div>
        <select className={`${controlClasses}`} value={lines} onChange={(e) => setLines(Number(e.target.value))}
          aria-label="Lines to read">
          <option value={100}>Last 100 lines</option>
          <option value={500}>Last 500 lines</option>
          <option value={1000}>Last 1,000 lines</option>
        </select>
        <div className="relative">
          <button className={buttonClasses} onClick={() => setExportOpen((open) => !open)} aria-expanded={exportOpen}>
            <IconDuotone icon="download" size="sm" />
            Save
            <IconSolid icon="chevron-down" size="xs" />
          </button>
          {exportOpen && (
            <div className="absolute right-0 z-10 mt-1 w-40 overflow-hidden rounded-md border border-gray-200 bg-white shadow-lg dark:border-gray-700 dark:bg-gray-800">
              {[['txt', 'As text'], ['json', 'As JSON'], ['csv', 'As CSV']].map(([format, text]) => (
                <button key={format} onClick={() => handleExport(format)}
                  className="block w-full px-4 py-2 text-left text-sm text-gray-700 hover:bg-gray-100 dark:text-gray-200 dark:hover:bg-gray-700">
                  {text}
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      {stats.total > 0 && (
        <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-sm text-gray-700 dark:text-gray-300">
          <span>{count(stats.total, 'line')}</span>
          {Object.entries(LOG_LEVEL_COLORS).map(([levelName, levelStyle]) => {
            const number = stats.byLevel[levelName] || 0
            if (number === 0) return null
            return (
              <span key={levelName} className="flex items-center gap-2">
                <span className="rounded-sm px-2 py-0.5 text-xs font-bold"
                  style={{ color: levelStyle.color, backgroundColor: levelStyle.bgColor }}>
                  {LEVEL_NAMES[levelName] || levelName}
                </span>
                {number.toLocaleString()}
              </span>
            )
          })}
        </div>
      )}

      <div className="min-h-96 flex-1 overflow-auto rounded-lg border border-gray-200 bg-white dark:border-gray-700 dark:bg-gray-900">
        {queryError ? (
          <div className="flex h-full items-center justify-center p-8 text-center">
            <div>
              <IconDuotone icon="circle-exclamation" size="2x" className="mb-3 text-red-500" />
              <p className="font-semibold text-red-700 dark:text-red-400">The log could not be read</p>
              <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">{queryError.message}</p>
              <button onClick={() => refetch()} className={`${buttonClasses} mt-4`}>Try again</button>
            </div>
          </div>
        ) : isLoading ? (
          <div className="flex h-full items-center justify-center p-8">
            <div className="spinner"></div>
          </div>
        ) : entries.length > 0 ? (
          <div className="divide-y divide-gray-100 dark:divide-gray-800">
            {entries.map((entry) =>
              entry.type !== 'log' ? (
                <div key={entry.key} className="px-4 py-1 font-mono text-xs text-gray-500 dark:text-gray-400">{entry.text}</div>
              ) : (
                <div
                  key={entry.key}
                  className={`flex items-start gap-3 px-4 py-1.5 hover:bg-gray-50 dark:hover:bg-gray-800/60 ${
                    entry.level === 'ERROR' || entry.level === 'CRITICAL' ? 'border-l-4 border-red-500' : ''
                  }`}
                >
                  <span className="min-w-44 shrink-0 font-mono text-xs leading-5 text-gray-500 dark:text-gray-400">
                    {entry.timestamp}
                  </span>
                  <span
                    className="min-w-22 shrink-0 rounded-sm px-2 text-center text-xs font-bold leading-5"
                    style={{
                      color: (LOG_LEVEL_COLORS[entry.level] || LOG_LEVEL_COLORS.INFO).color,
                      backgroundColor: (LOG_LEVEL_COLORS[entry.level] || LOG_LEVEL_COLORS.INFO).bgColor,
                    }}
                  >
                    {LEVEL_NAMES[entry.level] || entry.level}
                  </span>
                  <span className="min-w-48 shrink-0 truncate font-mono text-xs leading-5 text-purple-700 dark:text-purple-300">
                    {entry.component}
                  </span>
                  <span className="flex-1 whitespace-pre-wrap wrap-break-word font-mono text-sm leading-5 text-gray-900 dark:text-gray-100">
                    <LogMessage message={entry.message} search={search} />
                  </span>
                </div>
              )
            )}
          </div>
        ) : (
          <div className="flex h-full items-center justify-center p-8 text-center">
            <div>
              <p className="text-gray-700 dark:text-gray-300">No log lines match.</p>
              <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">Change the filters or read more lines.</p>
            </div>
          </div>
        )}
      </div>

      {stats.recentErrors?.length > 0 && (
        <div className="rounded-lg border border-red-200 bg-red-50 p-4 dark:border-red-800 dark:bg-red-900/20">
          <h2 className="mb-2 text-sm font-semibold text-red-800 dark:text-red-300">Latest errors</h2>
          <div className="space-y-1">
            {stats.recentErrors.slice(0, 3).map((error) => (
              <div key={error.key} className="text-xs text-gray-800 dark:text-gray-200">
                <span className="text-gray-500 dark:text-gray-400">{error.timestamp}</span>
                <span className="ml-2 text-red-700 dark:text-red-400">{error.component}</span>
                <span className="ml-2">{error.message}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

export default Logs
