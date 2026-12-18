import { describe, expect, it } from 'vitest';
import { startCheckerConfirm, startChecker } from './start-checker';

describe('startChecker', () => {
  it('should say what will run on this machine before it starts', () => {
    const text = startCheckerConfirm('SkillEvaluator Tier 3 (Skill Lift)');
    expect(text).toContain('Docker');
    expect(text).toContain('one at a time');
    expect(text).toContain('15 minutes');
    expect(text).toContain('API tokens');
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
