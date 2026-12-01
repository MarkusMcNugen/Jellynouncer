/**
 * The time a library sync has left, as "45s", "40m 0s" or "2h 1m"; null when none is left or none is known.
 * @param {number|null|undefined} seconds
 * @returns {string|null}
 */
export function syncEtaLabel(seconds) {
  if (!(seconds > 0)) {
    return null;
  }
  if (seconds < 60) {
    return `${Math.floor(seconds)}s`;
  }
  if (seconds < 3600) {
    return `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`;
  }
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}
