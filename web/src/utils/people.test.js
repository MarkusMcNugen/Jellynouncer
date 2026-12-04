import { describe, expect, it } from 'vitest'
import { uniquePeople } from './people'

describe('the people a detail window lists', () => {
  it('lists a person in the same part once, in order, and keeps the same person in another part', () => {
    const people = [
      { Name: 'Marlon Wayans', Role: 'Shorty', Type: 'Actor' },
      { Name: 'Shawn Wayans', Role: 'Ray', Type: 'Actor' },
      { Name: 'Marlon Wayans', Role: 'Shorty', Type: 'Actor' },
      { Name: 'Marlon Wayans', Role: '', Type: 'Writer' },
      { Name: 'Shawn Wayans', Role: 'Ray', Type: 'GuestStar' },
    ]

    expect(uniquePeople(people).map((person) => `${person.Name}: ${person.Role || person.Type}`))
      .toEqual(['Marlon Wayans: Shorty', 'Shawn Wayans: Ray', 'Marlon Wayans: Writer'])
  })

  it('lists no one when Jellyfin gives no people', () => {
    expect(uniquePeople(undefined)).toEqual([])
  })
})
