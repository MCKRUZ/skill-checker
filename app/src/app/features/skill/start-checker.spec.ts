import { describe, expect, it } from 'vitest';
import { startCheckerConfirm, startChecker } from './start-checker';

describe('startChecker', () => {
  it('should say what will run on this machine before it starts', () => {
    for (const tool of ['skillevaluator-t3', 'skillscan-test']) {
      const text = startCheckerConfirm(tool, 'The checker');
      expect(text).toContain('Run The checker?');
      expect(text).toContain('Docker');
      expect(text).toContain('15 minutes');
      expect(text).toContain('API tokens');
    }
  });

  it('should say how much work a Tier 3 run is, and not say it about the other checker', () => {
    const tier3 = startCheckerConfirm('skillevaluator-t3', 'Tier 3');
    expect(tier3).toContain('10 test tasks');
    expect(tier3).toContain('with and without the skill');
    expect(tier3).toContain('one at a time');
    expect(tier3).toContain('an hour');
    expect(startCheckerConfirm('skillscan-test', 'SkillScan')).not.toContain('10 test tasks');
  });

  it('should start a check limited to that one checker when Matt says yes', async () => {
    const calls: unknown[][] = [];
    const store = { check: async (...args: unknown[]) => void calls.push(args) };
    const started = await startChecker(
      store,
      'sk_1',
      'v_2',
      'skillevaluator-t3',
      'Tier 3',
      () => true,
    );
    expect(started).toBe(true);
    expect(calls).toEqual([['sk_1', 'v_2', { only: ['skillevaluator-t3'] }]]);
  });

  it('should start nothing when Matt says no', async () => {
    const calls: unknown[][] = [];
    const store = { check: async (...args: unknown[]) => void calls.push(args) };
    const started = await startChecker(
      store,
      'sk_1',
      'v_2',
      'skillevaluator-t3',
      'Tier 3',
      () => false,
    );
    expect(started).toBe(false);
    expect(calls).toEqual([]);
  });
});
