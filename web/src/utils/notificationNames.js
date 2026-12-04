// The names the web interface shows for a notification and its parts.
const twoDigits = (number) => String(number).padStart(2, '0')

// An item by its series, season and episode, a season by its series, a movie with its year, anything else by its
// own name
export function notificationName(notification) {
  const name = notification?.name || 'Unknown item'
  const details = notification?.metadata || {}
  const type = notification?.type
  if (type === 'Episode' && details.series_name) {
    const place = details.season_number != null && details.episode_number != null
      ? ` S${twoDigits(details.season_number)}E${twoDigits(details.episode_number)}`
      : ''
    return `${details.series_name}${place} · ${name}`
  }
  if (type === 'Season' && details.series_name) {
    return `${details.series_name}, ${name}`
  }
  if (type === 'Movie' && details.year) {
    return `${name} (${details.year})`
  }
  return name
}

// The Discord webhooks, by their key in the configuration
export const WEBHOOK_NAMES = { default: 'General', movies: 'Movies', tv: 'TV', music: 'Music' }

export const webhookName = (key) => WEBHOOK_NAMES[key] || key

// What happened to the item
export const EVENT_NAMES = { new: 'New', upgraded: 'Upgraded', deleted: 'Deleted' }

// Whether the notification reached Discord
export const STATUS_NAMES = { sent: 'Sent', failed: 'Failed', pending: 'Pending' }

// Plain names for Jellyfin's item kinds, as jellynouncer/template_files.py gives them to templates; a kind not listed
// keeps its own name
const KIND_NAMES = {
  Audio: 'Song',
  AudioBook: 'Audiobook',
  BoxSet: 'Collection',
  MusicAlbum: 'Album',
  MusicArtist: 'Artist',
  MusicVideo: 'Music video',
}

export const kindName = (type) => KIND_NAMES[type] || type

// The sites behind Jellyfin's provider id keys, by the names the sites use; a key not listed keeps its own name
const PROVIDER_NAMES = {
  Imdb: 'IMDb',
  Tmdb: 'TMDb',
  TmdbCollection: 'TMDb collection',
  Tvdb: 'TheTVDB',
  TvdbSlug: 'TheTVDB slug',
}

export const providerName = (key) => PROVIDER_NAMES[key] || key

// A count with its noun: "1 season", "2 seasons"
export const countOf = (count, singular, plural = `${singular}s`) => `${count} ${count === 1 ? singular : plural}`
