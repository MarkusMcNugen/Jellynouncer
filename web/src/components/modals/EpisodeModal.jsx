import { Fragment } from 'react'
import { Dialog, Transition } from '@headlessui/react'
import { XMarkIcon, PlayCircleIcon, TvIcon, CalendarIcon, ClockIcon, StarIcon } from '@heroicons/react/24/outline'
import useItemMetadata from '../../hooks/useItemMetadata'
import NotificationFooter from './NotificationFooter'
import { countOf } from '../../utils/notificationNames'
import { personKey, uniquePeople } from '../../utils/people'
import { subtitleLanguages } from '../../utils/tracks'

export default function EpisodeModal({ isOpen, onClose, notification }) {
  const { metadata, loading, error } = useItemMetadata(isOpen, notification, 'episode')
  // Jellyfin's details when it has the episode, otherwise the ones stored with the notification
  const stored = notification?.metadata ?? {}
  const seriesName = metadata?.series_name ?? stored.series_name
  const seasonNumber = metadata?.season_number ?? stored.season_number
  const episodeNumber = metadata?.episode_number ?? stored.episode_number

  const formatRuntime = (ticks) => {
    if (!ticks) return null
    const minutes = Math.round(ticks / 600000000)
    return `${minutes} min`
  }

  const formatDate = (dateStr) => {
    if (!dateStr) return null
    return new Date(dateStr).toLocaleDateString('en-US', { 
      year: 'numeric', 
      month: 'short', 
      day: 'numeric' 
    })
  }

  const formatEpisodeNumber = (season, episode) => {
    if (episode == null) return null
    if (!season) return `Episode ${episode}`
    return `S${String(season).padStart(2, '0')}E${String(episode).padStart(2, '0')}`
  }

  return (
    <Transition appear show={isOpen} as={Fragment}>
      <Dialog as="div" className="relative z-50" onClose={onClose}>
        <Transition.Child
          as={Fragment}
          enter="ease-out duration-300"
          enterFrom="opacity-0"
          enterTo="opacity-100"
          leave="ease-in duration-200"
          leaveFrom="opacity-100"
          leaveTo="opacity-0"
        >
          <div className="fixed inset-0 bg-black/75" />
        </Transition.Child>

        <div className="fixed inset-0 overflow-y-auto">
          <div className="flex min-h-full items-center justify-center p-4">
            <Transition.Child
              as={Fragment}
              enter="ease-out duration-300"
              enterFrom="opacity-0 scale-95"
              enterTo="opacity-100 scale-100"
              leave="ease-in duration-200"
              leaveFrom="opacity-100 scale-100"
              leaveTo="opacity-0 scale-95"
            >
              <Dialog.Panel className="w-full max-w-4xl transform overflow-hidden rounded-2xl bg-white dark:bg-gray-800 shadow-xl transition-all">
                {/* Header with backdrop */}
                <div className="relative h-56 bg-linear-to-br from-purple-500 to-pink-600">
                  {metadata?.backdrop_url && !metadata.deleted && (
                    <img 
                      src={metadata.backdrop_url} 
                      alt="" 
                      className="absolute inset-0 w-full h-full object-cover opacity-70"
                    />
                  )}
                  <div className="absolute inset-0 bg-linear-to-t from-black/80 via-black/40 to-transparent" />
                  
                  {/* Close button */}
                  <button
                    onClick={onClose}
                    className="absolute top-4 right-4 text-white hover:bg-white/20 rounded-lg p-2 transition-colors"
                  >
                    <XMarkIcon className="h-6 w-6" />
                  </button>

                  {/* Title overlay */}
                  <div className="absolute bottom-0 left-0 right-0 p-6">
                    <div className="flex items-end gap-4">
                      {metadata?.thumbnail_url && !metadata.deleted ? (
                        <img 
                          src={metadata.thumbnail_url} 
                          alt={metadata.name}
                          className="w-28 h-40 object-cover rounded-lg shadow-lg"
                        />
                      ) : (
                        <div className="w-28 h-40 bg-gray-700 rounded-lg shadow-lg flex items-center justify-center">
                          <PlayCircleIcon className="h-12 w-12 text-gray-500" />
                        </div>
                      )}
                      <div className="flex-1 text-white">
                        <div className="text-sm opacity-90 mb-1">
                          {seriesName && (
                            <span className="flex items-center gap-1">
                              <TvIcon className="h-4 w-4" />
                              {seriesName}
                            </span>
                          )}
                        </div>
                        <h2 className="text-2xl font-bold mb-2">
                          {[formatEpisodeNumber(seasonNumber, episodeNumber), metadata?.name || notification?.name]
                            .filter(Boolean).join(' · ')}
                        </h2>
                        <div className="flex flex-wrap gap-4 text-sm">
                          {metadata?.premiere_date && (
                            <span className="flex items-center gap-1">
                              <CalendarIcon className="h-4 w-4" />
                              {formatDate(metadata.premiere_date)}
                            </span>
                          )}
                          {metadata?.runtime_ticks > 0 && (
                            <span className="flex items-center gap-1">
                              <ClockIcon className="h-4 w-4" />
                              {formatRuntime(metadata.runtime_ticks)}
                            </span>
                          )}
                          {metadata?.community_rating > 0 && (
                            <span className="flex items-center gap-1">
                              <StarIcon className="h-4 w-4" />
                              {metadata.community_rating.toFixed(1)}/10
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                </div>

                {/* Content */}
                <div className="p-6">
                  {loading ? (
                    <div className="text-center py-8">
                      <div className="inline-block animate-spin rounded-full h-8 w-8 border-b-2 border-purple-500"></div>
                      <p className="mt-2 text-gray-500 dark:text-gray-400">Loading the details from Jellyfin...</p>
                    </div>
                  ) : error ? (
                    <div className="text-center py-8">
                      <p className="text-red-500">The details could not be loaded from Jellyfin.</p>
                      <p className="text-sm text-gray-500 dark:text-gray-400 mt-1">{error}</p>
                    </div>
                  ) : metadata?.deleted ? (
                    <div className="text-center py-8">
                      <p className="text-gray-500 dark:text-gray-400">This episode has been deleted from Jellyfin</p>
                    </div>
                  ) : (
                    <div className="space-y-6">
                      {/* Episode Info */}
                      <div className="bg-gray-50 dark:bg-gray-900 rounded-lg p-4">
                        <div className="grid grid-cols-2 md:grid-cols-4 gap-4 text-sm">
                          <div>
                            <p className="text-gray-500 dark:text-gray-400">Series</p>
                            <p className="font-medium text-gray-900 dark:text-white">{seriesName || 'Unknown'}</p>
                          </div>
                          <div>
                            <p className="text-gray-500 dark:text-gray-400">Season</p>
                            <p className="font-medium text-gray-900 dark:text-white">{seasonNumber ?? '-'}</p>
                          </div>
                          <div>
                            <p className="text-gray-500 dark:text-gray-400">Episode</p>
                            <p className="font-medium text-gray-900 dark:text-white">{episodeNumber ?? '-'}</p>
                          </div>
                          {metadata?.absolute_episode_number > 0 && (
                            <div>
                              <p className="text-gray-500 dark:text-gray-400">Absolute number</p>
                              <p className="font-medium text-gray-900 dark:text-white">{metadata.absolute_episode_number}</p>
                            </div>
                          )}
                        </div>
                      </div>

                      {/* Overview */}
                      {metadata?.overview && (
                        <div>
                          <h3 className="text-lg font-semibold mb-2 text-gray-900 dark:text-white">Story</h3>
                          <p className="text-gray-600 dark:text-gray-300 leading-relaxed">{metadata.overview}</p>
                        </div>
                      )}

                      {/* Cast */}
                      {metadata?.people && metadata.people.filter(p => p.Type === 'Actor').length > 0 && (
                        <div>
                          <h3 className="text-lg font-semibold mb-2 text-gray-900 dark:text-white">Guest stars</h3>
                          <div className="grid grid-cols-2 md:grid-cols-3 gap-3">
                            {uniquePeople(metadata.people.filter(p => p.Type === 'Actor')).map((person) => (
                              <div key={personKey(person)} className="flex items-center gap-2">
                                <div className="w-10 h-10 bg-gray-200 dark:bg-gray-700 rounded-full flex items-center justify-center">
                                  <span className="text-xs font-semibold text-gray-600 dark:text-gray-400">
                                    {person.Name?.charAt(0) || '?'}
                                  </span>
                                </div>
                                <div className="flex-1 min-w-0">
                                  <p className="text-sm font-medium text-gray-900 dark:text-white truncate">{person.Name}</p>
                                  {person.Role && <p className="text-xs text-gray-500 dark:text-gray-400 truncate">as {person.Role}</p>}
                                </div>
                              </div>
                            ))}
                          </div>
                        </div>
                      )}

                      {/* Technical Details */}
                      <div>
                        <h3 className="text-lg font-semibold mb-2 text-gray-900 dark:text-white">Picture and sound</h3>
                        <div className="grid grid-cols-2 md:grid-cols-3 gap-4 text-sm">
                          {metadata?.resolution && (
                            <div>
                              <span className="text-gray-500 dark:text-gray-400">Resolution:</span>
                              <span className="ml-2 text-gray-900 dark:text-white font-medium">{metadata.resolution}</span>
                              {metadata.hdr && <span className="ml-1 text-yellow-500">HDR</span>}
                            </div>
                          )}
                          {metadata?.video_codec && (
                            <div>
                              <span className="text-gray-500 dark:text-gray-400">Video:</span>
                              <span className="ml-2 text-gray-900 dark:text-white font-medium">{metadata.video_codec.toUpperCase()}</span>
                            </div>
                          )}
                          {metadata?.audio_codec && (
                            <div>
                              <span className="text-gray-500 dark:text-gray-400">Audio:</span>
                              <span className="ml-2 text-gray-900 dark:text-white font-medium">
                                {metadata.audio_codec.toUpperCase()}
                                {metadata.audio_channels > 0 && `, ${countOf(metadata.audio_channels, 'channel')}`}
                              </span>
                            </div>
                          )}
                          {metadata?.container && (
                            <div>
                              <span className="text-gray-500 dark:text-gray-400">Container:</span>
                              <span className="ml-2 text-gray-900 dark:text-white font-medium">{metadata.container.toUpperCase()}</span>
                            </div>
                          )}
                          {metadata?.aspect_ratio && (
                            <div>
                              <span className="text-gray-500 dark:text-gray-400">Aspect ratio:</span>
                              <span className="ml-2 text-gray-900 dark:text-white font-medium">{metadata.aspect_ratio}</span>
                            </div>
                          )}
                        </div>
                      </div>

                      {/* Media Streams */}
                      {metadata?.media_streams && metadata.media_streams.length > 0 && (
                        <div>
                          <h3 className="text-lg font-semibold mb-2 text-gray-900 dark:text-white">Tracks</h3>
                          <div className="space-y-2 text-sm">
                            {metadata.media_streams.filter(s => s.Type === 'Subtitle').length > 0 && (
                              <div>
                                <span className="text-gray-500 dark:text-gray-400">Subtitles:</span>
                                <span className="ml-2 text-gray-900 dark:text-white">
                                  {subtitleLanguages(metadata.media_streams)}
                                </span>
                              </div>
                            )}
                            {metadata.media_streams.filter(s => s.Type === 'Audio').length > 1 && (
                              <div>
                                <span className="text-gray-500 dark:text-gray-400">Audio tracks:</span>
                                <span className="ml-2 text-gray-900 dark:text-white">
                                  {metadata.media_streams
                                    .filter(s => s.Type === 'Audio')
                                    .map(s => `${s.Language || 'Unknown'} (${s.Codec})`)
                                    .join(', ')}
                                </span>
                              </div>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  <NotificationFooter notification={notification} />
                </div>
              </Dialog.Panel>
            </Transition.Child>
          </div>
        </div>
      </Dialog>
    </Transition>
  )
}