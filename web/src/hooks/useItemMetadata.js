import { useEffect, useState } from 'react'
import api from '../services/api'
import logger from '../services/logger'

// An item's current Jellyfin metadata while its notification is shown. A deleted item has none, so the
// notification's name stands in, as it does when the request fails. A response for a notification that is
// no longer shown is dropped.
export default function useItemMetadata(isOpen, notification, type) {
  const [metadata, setMetadata] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)

  useEffect(() => {
    if (notification?.event_type === 'deleted') {
      setMetadata({ name: notification.item_name, type, deleted: true })
      return undefined
    }
    if (!isOpen || !notification?.item_id) {
      return undefined
    }

    let current = true
    setLoading(true)
    setError(null)
    logger.debug(`Fetching ${type} metadata for item ${notification.item_id}`)
    api.get(`/api/jellyfin/item/${notification.item_id}`, { quiet: true })
      .then(response => {
        if (current) {
          setMetadata(response.data)
        }
      })
      .catch(err => {
        if (current) {
          logger.error(`Failed to fetch ${type} metadata`, err)
          setError(err.message)
          setMetadata({ name: notification.item_name, type, error: true })
        }
      })
      .finally(() => {
        if (current) {
          setLoading(false)
        }
      })
    return () => {
      current = false
    }
  }, [isOpen, notification, type])

  return { metadata, loading, error }
}
