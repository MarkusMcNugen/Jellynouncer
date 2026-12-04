import { describe, expect, it } from 'vitest'
import { countOf, kindName, notificationName, providerName, webhookName } from './notificationNames'

describe('names of a notification\'s parts', () => {
  it('names each webhook as the Config page does, and keeps an unknown key', () => {
    expect(['default', 'movies', 'tv', 'music', 'anime'].map(webhookName))
      .toEqual(['General', 'Movies', 'TV', 'Music', 'anime'])
  })

  it('gives Jellyfin kinds plain names and keeps the plain ones', () => {
    expect(['Audio', 'MusicAlbum', 'MusicVideo', 'AudioBook', 'BoxSet', 'Movie', 'Book'].map(kindName))
      .toEqual(['Song', 'Album', 'Music video', 'Audiobook', 'Collection', 'Movie', 'Book'])
  })

  it('names the sites behind Jellyfin provider ids and keeps an unknown key', () => {
    expect(['Imdb', 'Tmdb', 'Tvdb', 'TvdbSlug', 'Zap2It'].map(providerName))
      .toEqual(['IMDb', 'TMDb', 'TheTVDB', 'TheTVDB slug', 'Zap2It'])
  })

  it('counts with the singular for one and the plural otherwise', () => {
    expect([0, 1, 2].map((n) => countOf(n, 'season'))).toEqual(['0 seasons', '1 season', '2 seasons'])
    expect(countOf(1, 'series', 'series')).toBe('1 series')
  })
})

describe('notificationName', () => {
  it('names an episode with its series, season and episode', () => {
    expect(notificationName({
      name: 'Gravity',
      type: 'Episode',
      metadata: { series_name: 'The Universe', season_number: 2, episode_number: 17 },
    })).toBe('The Universe S02E17 · Gravity')
  })

  it('names an episode without numbers by its series', () => {
    expect(notificationName({ name: 'Pilot', type: 'Episode', metadata: { series_name: 'Lost' } }))
      .toBe('Lost · Pilot')
  })

  it('names a season with its series and a movie with its year', () => {
    expect(notificationName({ name: 'Season 2', type: 'Season', metadata: { series_name: 'The Universe' } }))
      .toBe('The Universe, Season 2')
    expect(notificationName({ name: 'Dune', type: 'Movie', metadata: { year: 2021 } })).toBe('Dune (2021)')
  })

  it('falls back to the item name, then to a placeholder', () => {
    expect(notificationName({ name: 'Gravity', type: 'Episode' })).toBe('Gravity')
    expect(notificationName({})).toBe('Unknown item')
  })
})
