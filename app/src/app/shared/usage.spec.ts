import { SkillUsage } from '../core/models';
import { usageLine } from './usage';

const NOW = Date.parse('2026-12-14T12:00:00Z');

function usage(over: Partial<SkillUsage> = {}): SkillUsage {
  return {
    uses: 12,
    uses_30d: 4,
    uses_60d: 9,
    uses_90d: 9,
    by_claude: 10,
    by_command: 2,
    last_used: '2026-12-11T12:00:00Z',
    projects: [],
    ...over,
  };
}

describe('usage line', () => {
  it('should say how often and how recently a skill ran', () => {
    expect(usageLine(usage(), true, NOW)).toBe('12 runs · last run 3 days ago · 4 in 30 days');
  });

  it('should leave out the 30-day count when it is zero', () => {
    expect(
      usageLine(usage({ uses: 1, uses_30d: 0, last_used: '2026-08-01T00:00:00Z' }), true, NOW),
    ).toBe('1 run · last run 136 days ago');
  });

  it('should say no runs were found only once the logs have been read', () => {
    expect(usageLine(null, true, NOW)).toBe('No runs found');
    expect(usageLine(null, false, NOW)).toBe('');
  });
});
