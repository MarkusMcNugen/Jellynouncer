import { useEffect, useState } from 'react'
import api from '../services/api'
import logger from '../services/logger'

// An item's current Jellyfin metadata while its notification is shown. The notification is a history row, whose
// id is the Jellyfin item id. A deleted item has no metadata, so the notification's name stands in, as it does
// when the request fails. A response for a notification that is no longer shown is dropped, and an answer counts
// only for the item it was requested for, so a window never shows another item's metadata while it loads.
export default function useItemMetadata(isOpen, notification, type) {
  // The last answer, with the id of the item it answers for
  const [answer, setAnswer] = useState(null)
  const deleted = notification?.event === 'deleted'
  const id = isOpen && !deleted ? notification?.id : undefined
  const name = notification?.name

  useEffect(() => {
    if (!id) {
      return undefined
    }
    let current = true
    logger.debug(`Fetching ${type} metadata for item ${id}`)
    api.get(`/api/jellyfin/item/${encodeURIComponent(id)}`, { quiet: true }).then(
      (response) => {
        if (current) {
          setAnswer({ id, metadata: response.data, error: null })
        }
      },
      (err) => {
        if (current) {
          logger.error(`Failed to fetch ${type} metadata`, err)
          setAnswer({ id, metadata: { name, type, error: true }, error: err.message })
        }
      },
    )
    return () => {
      current = false
    }
  }, [id, name, type])

  if (deleted) {
    return { metadata: { name, type, deleted: true }, loading: false, error: null }
  }
  const answered = Boolean(id) && answer?.id === id
  return {
    metadata: answered ? answer.metadata : null,
    loading: Boolean(id) && !answered,
    error: answered ? answer.error : null,
  }
}
