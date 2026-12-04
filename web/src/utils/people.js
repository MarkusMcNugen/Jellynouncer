// What makes a person one entry in a detail window's list: their name with their role, or their kind when the role is
// empty
export const personKey = (person) => `${person.Name}\u0000${person.Role || person.Type}`

// The people a detail window lists, in Jellyfin's order, each name with its role (or its kind, when the role is
// empty) once: Jellyfin can hold the same person in the same part more than once
export const uniquePeople = (people) => {
  const seen = new Set()
  return (people || []).filter((person) => {
    const key = personKey(person)
    if (seen.has(key)) {
      return false
    }
    seen.add(key)
    return true
  })
}
