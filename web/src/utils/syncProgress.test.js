// The Overview's sync tooltip labels the time a library sync has left in seconds, minutes or hours, and has no
// label while no time is left or none is known.
import { describe, expect, it } from 'vitest';
import { syncEtaLabel } from './syncProgress';

describe('syncEtaLabel', () => {
  it('gives no label without time left', () => {
    expect([syncEtaLabel(0), syncEtaLabel(null), syncEtaLabel(undefined)]).toEqual([null, null, null]);
  });

  it('labels seconds, minutes and hours', () => {
    expect([syncEtaLabel(45), syncEtaLabel(2400), syncEtaLabel(7260)]).toEqual(['45s', '40m 0s', '2h 1m']);
  });
});
