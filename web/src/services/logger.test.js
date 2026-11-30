// The client logger ships entries to the server only at or above the active level, and never ships
// passwords, tokens, request bodies or headers.
import { AxiosError } from 'axios';
import log from 'loglevel';
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

let logger;
let queuedAtLoad;

beforeAll(async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ ok: false, json: () => Promise.resolve({}) })));
  localStorage.setItem('jellynouncer_pending_logs', JSON.stringify([{ message: 'password=stored-unredacted' }]));
  ({ default: logger } = await import('./logger.js'));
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
