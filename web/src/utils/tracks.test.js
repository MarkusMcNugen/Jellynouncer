import { describe, expect, it } from 'vitest'
import { subtitleLanguages } from './tracks'

const subtitle = (Language) => ({ Type: 'Subtitle', Codec: 'subrip', Language })

describe('the subtitle languages a detail window lists', () => {
  it('names each language once, where it first appears, counting the ones several tracks share', () => {
    const streams = ['por', 'por', 'eng', 'eng', 'deu', 'spa'].map(subtitle)

    expect(subtitleLanguages(streams)).toBe('por (2), eng (2), deu, spa')
  })

  it('counts the tracks without a language as one entry instead of naming their format', () => {
    const streams = [subtitle('eng'), ...Array.from({ length: 30 }, () => subtitle(undefined))]

    expect(subtitleLanguages(streams)).toBe('eng, 30 without a language')
  })

  it('leaves out the video and audio streams', () => {
    const streams = [{ Type: 'Video', Codec: 'hevc' }, { Type: 'Audio', Codec: 'aac', Language: 'jpn' }, subtitle('eng')]

    expect(subtitleLanguages(streams)).toBe('eng')
  })

  it('lists nothing when there are no subtitle tracks', () => {
    expect(subtitleLanguages(undefined)).toBe('')
  })
})
