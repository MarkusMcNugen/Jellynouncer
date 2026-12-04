// The client logger ships entries to the server only at or above the active level, and never ships
// passwords, tokens, request bodies or headers.
import { AxiosError } from 'axios';
import log from 'loglevel';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

let logger;
let fitEntry;
let MAX_ENTRY_BYTES;
let MAX_REPORT_ENTRIES;
let queuedAtLoad;

beforeAll(async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ ok: false, json: () => Promise.resolve({}) })));
  localStorage.setItem('jellynouncer_pending_logs', JSON.stringify([{ message: 'password=stored-unredacted' }]));
  ({ default: logger, fitEntry, MAX_ENTRY_BYTES, MAX_REPORT_ENTRIES } = await import('./logger.js'));
  queuedAtLoad = JSON.stringify(logger.logQueue);
});

afterAll(() => {
  clearInterval(logger.batchTimer);
  vi.unstubAllGlobals();
});

beforeEach(() => {
  log.setLevel('info');
  logger.logQueue = [];
});

const shipped = () => JSON.stringify(logger.logQueue);

describe('client logger', () => {
  it('queues only entries at or above the active level', () => {
    logger.debug('quiet detail');
    logger.info('visible event');

    expect(logger.logQueue.map(entry => entry.message)).toEqual(['visible event']);
  });

  it('keeps queueing after the level changes', () => {
    log.setLevel('debug');
    logger.debug('now visible');

    expect(logger.logQueue.map(entry => entry.message)).toEqual(['now visible']);
  });

  it('redacts secret values in the message and the metadata', () => {
    logger.info('signing in', {
      username: 'admin',
      password: 'hunter2',
      refresh_token: 'refresh-abc',
      headers: { Authorization: 'Bearer access-xyz' },
      settings: { api_key: 'key-123', subscriber_pin: '4321', subscriberPin: '8765' },
      first_notification: { discord_webhook: 'https://discord.com/api/webhooks/1/hook-secret' },
      has_discord_webhook: 'https://discord.com/api/webhooks/2/other-hook-secret',
    });

    for (const secret of ['hunter2', 'refresh-abc', 'access-xyz', 'key-123', '4321', '8765', 'hook-secret']) {
      expect(shipped()).not.toContain(secret);
    }
    expect(logger.logQueue[0].metadata.username).toBe('admin');
  });

  it('never ships the request body, parameters or headers of a failed request', () => {
    const error = new AxiosError('Request failed with status code 400', 'ERR_BAD_REQUEST', {
      method: 'put',
      url: '/api/auth/password',
      data: '{"current_password":"old-secret","new_password":"new-secret"}',
      params: { refresh: 'param-secret' },
      headers: { Authorization: 'Bearer access-xyz', 'Content-Type': 'application/json' },
    });

    logger.error('Failed to change password', error);

    for (const secret of ['old-secret', 'new-secret', 'param-secret', 'access-xyz']) {
      expect(shipped()).not.toContain(secret);
    }
    expect(shipped()).toContain('/api/auth/password');
    expect(shipped()).toContain('Request failed with status code 400');
  });

  it('deletes entries stored before redaction without sending them', () => {
    expect(queuedAtLoad).not.toContain('stored-unredacted');
    expect(localStorage.getItem('jellynouncer_pending_logs')).toBeNull();
  });

  it('logs the page without its query string', () => {
    window.history.pushState({}, '', '/reset?token=reset-secret');

    logger.info('page opened');

    expect(logger.logQueue[0].url.endsWith('/reset')).toBe(true);
    expect(shipped()).not.toContain('reset-secret');
  });
});

const entryOf = (message, metadata = {}) => ({
  timestamp: 't', level: 'ERROR', sessionId: 's', url: '/page', message, metadata, userAgent: 'agent',
});
const sizeOf = (entry) => new TextEncoder().encode(JSON.stringify(entry)).length;

describe('reports to the server', () => {
  it('cuts an entry too large to send at the end of its message', () => {
    const fitted = fitEntry(entryOf(`start ${'x'.repeat(20000)}`));

    expect(sizeOf(fitted)).toBeLessThanOrEqual(MAX_ENTRY_BYTES);
    expect(fitted.message.startsWith('start ')).toBe(true);
    expect(fitted.message.endsWith(' [cut]')).toBe(true);
  });

  it('replaces metadata too large to send beside the message', () => {
    const fitted = fitEntry(entryOf('short', { stack: 's'.repeat(20000) }));

    expect(fitted.metadata).toEqual({ omitted: 'too large to send' });
    expect(fitted.message).toBe('short');
  });

  it('leaves an entry that fits as it is', () => {
    const entry = entryOf('small', { line: 1 });

    expect(fitEntry(entry)).toEqual(entry);
  });

  it('sends at most a hundred entries in one report and keeps the rest', async () => {
    fetch.mockResolvedValueOnce({ ok: true, status: 200 });
    logger.logQueue = Array.from({ length: 250 }, (_, index) => entryOf(`entry ${index}`));

    await logger.flushLogs();

    expect(JSON.parse(fetch.mock.lastCall[1].body).logs).toHaveLength(MAX_REPORT_ENTRIES);
    expect(logger.logQueue).toHaveLength(150);
  });

  it('drops a report the server refuses as too large or malformed', async () => {
    for (const status of [413, 422]) {
      fetch.mockResolvedValueOnce({ ok: false, status });
      logger.logQueue = [entryOf('refused')];

      await logger.flushLogs();

      expect(logger.logQueue).toEqual([]);
    }
  });

  it('keeps a report the server could not take, to send again', async () => {
    fetch.mockResolvedValueOnce({ ok: false, status: 503 });
    logger.logQueue = [entryOf('kept')];

    await logger.flushLogs();

    expect(logger.logQueue.map(entry => entry.message)).toEqual(['kept']);
  });
});
