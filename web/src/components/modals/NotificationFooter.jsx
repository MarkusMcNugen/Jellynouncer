import { EVENT_NAMES, STATUS_NAMES, webhookName } from '../../utils/notificationNames'

const EVENT_COLORS = {
  new: 'text-green-600 dark:text-green-400',
  upgraded: 'text-blue-600 dark:text-blue-400',
  deleted: 'text-red-600 dark:text-red-400',
}

const STATUS_COLORS = {
  sent: 'text-green-600 dark:text-green-400',
  failed: 'text-red-600 dark:text-red-400',
}

const muted = 'text-gray-500 dark:text-gray-400'
const plain = 'font-medium text-gray-700 dark:text-gray-300'

// The bottom of a detail window: the notification's event and time, the webhook it went to, how long it took,
// whether it reached Discord, and the error when it did not. A part the notification lacks is left out.
export default function NotificationFooter({ notification }) {
  const {
    event,
    timestamp,
    discord_webhook: webhook,
    processing_time_ms: took,
    status,
    error_message: errorText,
  } = notification ?? {}

  return (
    <div className="mt-6 space-y-3 border-t border-gray-200 pt-6 text-sm dark:border-gray-700">
      <div className="flex items-center justify-between">
        <div className={muted}>
          Event: <span className={`font-medium ${EVENT_COLORS[event] ?? plain}`}>{EVENT_NAMES[event] ?? event}</span>
        </div>
        {timestamp && <div className={muted}>{new Date(timestamp).toLocaleString()}</div>}
      </div>

      {(webhook || took != null) && (
        <div className="flex items-center justify-between">
          <div className={muted}>
            {webhook && <>Webhook: <span className={plain}>{webhookName(webhook)}</span></>}
          </div>
          {took != null && (
            <div className={muted}>
              Time taken: <span className={took > 1000 ? 'font-medium text-yellow-600 dark:text-yellow-400' : plain}>
                {took} ms
              </span>
            </div>
          )}
        </div>
      )}

      {status && (
        <div className={muted}>
          Status: <span className={`font-medium ${STATUS_COLORS[status] ?? 'text-yellow-600 dark:text-yellow-400'}`}>
            {STATUS_NAMES[status] ?? status}
          </span>
        </div>
      )}

      {status === 'failed' && errorText && (
        <div className="rounded-md bg-red-50 p-2 text-red-700 dark:bg-red-900/20 dark:text-red-300">
          <span className="font-medium">Error: </span>
          {errorText}
        </div>
      )}
    </div>
  )
}
