import { describe, expect, it } from 'vitest';
import { InventorySkill, SkillMade } from '../../core/skill-inventory-models';
import { madeColumn, madeSource, madeWord } from './made-words';

function withMade(made: Partial<SkillMade>): InventorySkill {
  return {
    made: { kind: 'made', source: '', url: '', reason: '', by_hand: false, ...made },
  } as InventorySkill;
}

describe('madeWord', () => {
  it('should say who made it in plain words, never "Your skill"', () => {
    expect(madeWord(withMade({ kind: 'made' }))).toBe('Made by you');
    expect(madeWord(withMade({ kind: 'downloaded' }))).toBe('Downloaded');
    expect(madeWord(withMade({ kind: 'probably' }))).toBe('Probably downloaded');
    expect(madeWord(withMade({ kind: 'unchecked' }))).toBe('Not checked yet');
    expect(madeWord(withMade({ kind: 'unknown' }))).toBe('Can’t tell');
  });
});

describe('madeSource', () => {
  it('should name where a download came from, and say a label was set by hand', () => {
    expect(madeSource(withMade({ kind: 'downloaded', source: 'blader/humanizer' }))).toBe(
      'blader/humanizer',
    );
    expect(madeSource(withMade({ kind: 'made', by_hand: true }))).toBe('Set by you');
    expect(madeSource(withMade({ kind: 'made', source: 'MCKRUZ/skeptic-skill' }))).toBe(
      'MCKRUZ/skeptic-skill',
    );
    expect(madeSource(withMade({ kind: 'made' }))).toBe('');
  });
});

describe('madeColumn', () => {
  it('should filter and group by the kind alone, so every download lands in one choice', () => {
    const col = madeColumn();
    expect(col.filter).toBe('choice');
    expect(col.text!(withMade({ kind: 'downloaded', source: 'a/b' }))).toBe('Downloaded');
    expect(col.text!(withMade({ kind: 'downloaded', source: 'c/d' }))).toBe('Downloaded');
  });

  it('should sort made first, then downloads, likely downloads and the unknown last', () => {
    const col = madeColumn();
    const order = (['unknown', 'probably', 'made', 'unchecked', 'downloaded'] as const)
      .map((kind) => withMade({ kind }))
      .sort((a, b) => Number(col.value(a)) - Number(col.value(b)))
      .map((s) => s.made.kind);
    expect(order).toEqual(['made', 'downloaded', 'probably', 'unchecked', 'unknown']);
  });
});
