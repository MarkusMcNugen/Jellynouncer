// Where a Jellyfin library's items are announced, as the Discord settings show it
import { WEBHOOK_NAMES } from './notificationNames';

// What a library's route can be; '' leaves each item to the webhook for its kind
export const ROUTE_OPTIONS = [
  ['', "By each item's kind"],
  ...Object.entries(WEBHOOK_NAMES).map(([key, name]) => [key, `${name} webhook`]),
  ['none', 'Do not announce'],
];

// The webhook the items of each kind of Jellyfin library go to by their kind: a movies library holds movies, a shows
// library series, seasons and episodes, a music library songs, albums and artists, and every other kind of item goes
// to the general webhook. A mixed library has no entry, since each of its items goes by its own kind.
const KIND_WEBHOOK = {
  movies: 'movies', tvshows: 'tv', music: 'music',
  books: 'default', boxsets: 'default', homevideos: 'default', musicvideos: 'default', playlists: 'default',
};

const isOn = (webhook) => Boolean(webhook?.enabled && webhook?.url);

// Where a library's items are posted: 'none' when it is set not to announce, the key of the webhook they go to, null
// when no webhook they could go to is on, or undefined when that depends on each item's kind
export const destination = (route, kind, webhooks) => {
  if (route === 'none') {
    return 'none';
  }
  if (route && isOn(webhooks[route])) {
    return route;
  }
  const byKind = KIND_WEBHOOK[kind];
  if (byKind === undefined) {
    return undefined;
  }
  return [byKind, 'default'].find((key) => isOn(webhooks[key])) ?? null;
};

// The line under a library's setting saying where its items go, as {warning, text}, or null when the setting alone
// says it
export const routeNote = (route, kind, webhooks) => {
  const goesTo = destination(route, kind, webhooks);
  if (goesTo === 'none' || (route && goesTo === route)) {
    return null;
  }
  if (goesTo === null) {
    return { warning: true, text: 'No webhook these items could go to is turned on.' };
  }
  const where = goesTo ? `to the ${WEBHOOK_NAMES[goesTo]} webhook` : 'each by its kind';
  if (route) {
    return { warning: true, text: `The ${WEBHOOK_NAMES[route]} webhook is turned off, so these go ${where}.` };
  }
  return {
    warning: false,
    text: goesTo ? `Posts to the ${WEBHOOK_NAMES[goesTo]} webhook.` : 'Each item posts to the webhook for its kind.',
  };
};
