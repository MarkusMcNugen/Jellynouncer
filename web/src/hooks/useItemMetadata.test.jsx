// @vitest-environment jsdom
// A detail window's data: the hook requests the item by the history row's id, and the footer names the row's
// event, time, webhook, time taken, status and error.
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

vi.mock('react-hot-toast', () => ({ default: { error: vi.fn(), success: vi.fn() } }));
vi.mock('../services/logger', () => ({ default: { debug: vi.fn(), info: vi.fn(), warn: vi.fn(), error: vi.fn() } }));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let api;
let useItemMetadata;
let NotificationFooter;
let container;
let root;

beforeAll(async () => {
  ({ default: api } = await import('../services/api.js'));
  ({ default: useItemMetadata } = await import('./useItemMetadata.js'));
  ({ default: NotificationFooter } = await import('../components/modals/NotificationFooter.jsx'));
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});

// Renders the element and lets its requests finish
async function render(element) {
  container = document.createElement('div');
  document.body.appendChild(container);
  root = createRoot(container);
  await act(async () => root.render(element));
  await act(async () => new Promise((resolve) => setTimeout(resolve, 0)));
}

// A history row as /api/notifications and /api/overview list it
const ROW = {
  id: 'item-1', name: 'Gravity', type: 'Episode', event: 'new', status: 'sent', timestamp: '2026-12-01T09:00:00+00:00'
};

function Shown({ notification }) {
  const { metadata } = useItemMetadata(true, notification, 'episode');
  return <p>{metadata ? `${metadata.name}${metadata.deleted ? ' (deleted)' : ''}` : 'nothing'}</p>;
}

describe('detail window data', () => {
  it('requests the item by the history row id', async () => {
    const urls = [];
    api.defaults.adapter = async (config) => {
      urls.push(config.url);
      return { data: { id: 'item-1', name: 'Gravity from Jellyfin' }, status: 200, statusText: 'OK', headers: {}, config, request: {} };
    };

    await render(<Shown notification={ROW} />);

    expect(urls).toEqual(['/api/jellyfin/item/item-1']);
    expect(container.textContent).toBe('Gravity from Jellyfin');
  });

  it('shows a deleted item by its stored name without a request', async () => {
    const urls = [];
    api.defaults.adapter = async (config) => {
      urls.push(config.url);
      throw new Error('no request expected');
    };

    await render(<Shown notification={{ ...ROW, event: 'deleted' }} />);

    expect(urls).toEqual([]);
    expect(container.textContent).toBe('Gravity (deleted)');
  });

  it('names the event, time, webhook, time taken, status and error in the footer', async () => {
    await render(<NotificationFooter notification={{
      ...ROW, event: 'upgraded', discord_webhook: 'tv', processing_time_ms: 250, status: 'failed',
      error_message: 'Discord refused the message'
    }} />);

    const text = container.textContent;
    for (const part of ['Event: Upgraded', 'Webhook: TV', 'Time taken: 250 ms', 'Status: Failed',
      'Error: Discord refused the message', new Date(ROW.timestamp).toLocaleString()]) {
      expect(text).toContain(part);
    }
    expect(text).not.toContain('Invalid Date');
  });

  it('leaves out the parts an overview row lacks', async () => {
    await render(<NotificationFooter notification={{ id: 'item-1', name: 'Gravity', event: 'new' }} />);

    expect(container.textContent).toBe('Event: New');
  });
});
