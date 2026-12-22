import { describe, expect, it } from 'vitest';

import { buildCalendarIndicators } from '@/lib/outfits/calendar-indicators';

const suggested = (suggested_for: string, origin?: string, occasion = 'casual') => ({ suggested_for, origin, occasion });
const day = (flags: Partial<{ scheduled: boolean; onDemand: boolean; worn: boolean }>) => ({
  scheduled: false, onDemand: false, worn: false, ...flags,
});

describe('buildCalendarIndicators', () => {
  it('marks scheduled and on-demand suggestions apart', () => {
    const map = buildCalendarIndicators(
      [suggested('2026-07-30', 'scheduled'), suggested('2026-07-31', 'on_demand'), suggested('2026-08-01', 'manual'), suggested('2026-08-02', 'external')],
      [],
    );
    expect(map.get('2026-07-30')).toEqual(day({ scheduled: true }));
    for (const date of ['2026-07-31', '2026-08-01', '2026-08-02']) expect(map.get(date)).toEqual(day({ onDemand: true }));
  });

  it('gives an origin it does not know one dot', () => {
    const map = buildCalendarIndicators([suggested('2026-07-30'), suggested('2026-07-31', 'inspiration')], []);
    expect(map.get('2026-07-30')).toEqual(day({ scheduled: true }));
    expect(map.get('2026-07-31')).toEqual(day({ scheduled: true }));
  });

  it('marks no day for a suggested pairing, by occasion or origin', () => {
    const map = buildCalendarIndicators(
      [suggested('2026-07-30', 'external', 'pairing'), suggested('2026-07-31', 'pairing')],
      [],
    );
    expect(map.size).toBe(0);
  });

  it('marks a worn day, a worn pairing included, beside any suggestion', () => {
    const map = buildCalendarIndicators([suggested('2026-07-30', 'scheduled')], ['2026-07-30', '2026-07-31']);
    expect(map.get('2026-07-30')).toEqual(day({ scheduled: true, worn: true }));
    expect(map.get('2026-07-31')).toEqual(day({ worn: true }));
  });
});
