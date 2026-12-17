import { describe, expect, it } from 'vitest';
import { verdictTone } from './verdict-tone';

describe('verdictTone', () => {
  it('should show a checker that only partly ran as a warning, not a pass', () => {
    // NVIDIA Tier 1 said "incomplete" (its secrets scan never ran) and the table showed it green.
    expect(verdictTone('incomplete')).toBe('warn');
    expect(verdictTone('needs work')).toBe('warn');
    expect(verdictTone('CAUTION')).toBe('warn');
  });

  it('should show green only for words that mean the skill passed', () => {
    for (const word of ['pass', 'passed', 'clean', 'safe', 'SAFE', 'valid', 'good', 'helps']) {
      expect(verdictTone(word)).toBe('good');
    }
  });

  it('should show red for words that mean the skill failed', () => {
    for (const word of ['fail', 'failed', 'unsafe', 'flagged', 'hurts', 'DO_NOT_INSTALL']) {
      expect(verdictTone(word)).toBe('bad');
    }
  });

  it('should keep a word it does not know neutral rather than green', () => {
    expect(verdictTone('something new')).toBe('plain');
    expect(verdictTone('')).toBe('plain');
  });
});
