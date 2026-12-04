// @vitest-environment jsdom
// The Libraries section of the Discord settings: one setting per Jellyfin library, a line saying where its items go
// when the setting alone does not say, and a setting for a route whose library Jellyfin no longer has.
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { AxiosError } from 'axios';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../services/logger', () => ({ default: { debug: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn() } }));
vi.mock('./FontAwesomeIcon', () => ({ Icon: () => null }));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let api;
let LibraryRoutes;
let destination;
let container;
let root;

beforeAll(async () => {
  ({ default: api } = await import('../services/api.js'));
  ({ default: LibraryRoutes } = await import('./LibraryRoutes.jsx'));
  ({ destination } = await import('../utils/libraryRoutes.js'));
});

// Removes what a test rendered, if it rendered anything
afterEach(async () => {
  if (root) {
    await act(async () => root.unmount());
    container.remove();
    root = null;
  }
});

const LIBRARIES = [
  { id: 'kids', name: 'Movies - Kids', kind: 'movies' },
  { id: 'anime', name: 'Shows - Anime', kind: 'tvshows' },
  { id: 'mixed', name: 'Everything', kind: null },
];

const ON = { enabled: true, url: 'https://discord.com/api/webhooks/1/a' };
const OFF = { enabled: false, url: '' };
const WEBHOOKS = { default: ON, movies: ON, tv: ON, music: OFF };

// Answers the library request with `libraries`, or refuses it with `failure` ({status, detail}) as the server does
function serve({ libraries, failure }) {
  api.defaults.adapter = async (config) => {
    if (failure) {
      const response = { data: { detail: failure.detail }, status: failure.status, statusText: '', headers: {}, config };
      throw new AxiosError('Request failed', 'ERR_BAD_RESPONSE', config, null, response);
    }
    return { data: { libraries }, status: 200, statusText: 'OK', headers: {}, config, request: {} };
  };
}

// Renders the section and lets its library request finish
async function render(props) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(<LibraryRoutes webhooks={WEBHOOKS} onChange={vi.fn()} {...props} />));
  await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
}

const field = (label) => [...container.querySelectorAll('label')]
  .find((element) => element.querySelector('span')?.textContent === label).parentElement;
const select = (label) => field(label).querySelector('select');
const note = (label) => field(label).parentElement.querySelector('p')?.textContent;

async function choose(label, value) {
  const element = select(label);
  const setValue = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set;
  await act(async () => {
    setValue.call(element, value);
    element.dispatchEvent(new Event('change', { bubbles: true }));
  });
}

describe('where a library posts', () => {
  it('follows its route, falls back to the kind when that webhook is off, and posts nothing for none', () => {
    expect(destination('none', 'movies', WEBHOOKS)).toBe('none');
    expect(destination('tv', 'movies', WEBHOOKS)).toBe('tv');
    expect(destination('music', 'movies', WEBHOOKS)).toBe('movies');
    expect(destination('', 'movies', { ...WEBHOOKS, movies: OFF })).toBe('default');
    expect(destination('', 'books', WEBHOOKS)).toBe('default');
    expect(destination('', null, WEBHOOKS)).toBeUndefined();
    expect(destination('', 'movies', { default: OFF, movies: OFF, tv: OFF, music: OFF })).toBeNull();
  });
});

describe('library settings', () => {
  it('lists each library with its route and says where its items go', async () => {
    serve({ libraries: LIBRARIES });
    await render({ routes: { anime: 'music' } });

    expect(select('Movies - Kids').value).toBe('');
    expect(note('Movies - Kids')).toBe('Posts to the Movies webhook.');
    expect(select('Shows - Anime').value).toBe('music');
    expect(note('Shows - Anime')).toBe('The Music webhook is turned off, so these go to the TV webhook.');
    expect(note('Everything')).toBe('Each item posts to the webhook for its kind.');
  });

  it("sets a route, and removes one set back to each item's kind", async () => {
    serve({ libraries: LIBRARIES });
    const onChange = vi.fn();
    await render({ routes: { anime: 'tv' }, onChange });

    await choose('Movies - Kids', 'none');
    await choose('Shows - Anime', '');

    expect(onChange.mock.calls).toEqual([[{ anime: 'tv', kids: 'none' }], [{}]]);
  });

  it('shows a route whose library Jellyfin no longer has, so it can be removed', async () => {
    serve({ libraries: LIBRARIES });
    const onChange = vi.fn();
    await render({ routes: { gone: 'movies' }, onChange });

    expect(select('A library Jellyfin no longer has').value).toBe('movies');
    await choose('A library Jellyfin no longer has', '');

    expect(onChange).toHaveBeenCalledWith({});
  });

  it('says why when the libraries cannot be read', async () => {
    serve({ failure: { status: 503, detail: 'Jellyfin is not connected' } });
    await render({ routes: { kids: 'none' } });

    expect(container.textContent).toContain('Jellyfin is not connected. Settings already made here keep working.');
    expect(container.querySelector('select')).toBeNull();
  });
});
