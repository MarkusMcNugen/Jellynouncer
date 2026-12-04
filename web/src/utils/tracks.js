// A detail window's subtitle languages: each language once, where a track first names it, with how many tracks have it
// when that is more than one, then the tracks without a language as one entry, such as
// "por (2), eng (2), deu, 30 without a language"
export const subtitleLanguages = (streams) => {
  const counts = new Map()
  let unnamed = 0
  for (const stream of streams || []) {
    if (stream.Type !== 'Subtitle') {
      continue
    }
    const language = (stream.Language || '').trim()
    if (language) {
      counts.set(language, (counts.get(language) || 0) + 1)
    } else {
      unnamed += 1
    }
  }
  const parts = [...counts].map(([language, count]) => (count > 1 ? `${language} (${count})` : language))
  if (unnamed > 0) {
    parts.push(`${unnamed} without a language`)
  }
  return parts.join(', ')
}
