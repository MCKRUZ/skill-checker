import { describe, expect, it } from 'vitest';
import { ProjectChoice } from '../../core/models';
import { choiceOf, matching, modeOf, sameChoice } from './where-words';

const PROJECTS: ProjectChoice[] = [
  { path: 'C:\\r\\executive-eye', name: 'executive-eye', parent: '~\\Code Repos\\MCKRUZ' },
  { path: 'C:\\Users\\me\\Downloads', name: 'Downloads', parent: '~' },
  { path: 'D:\\', name: 'D:\\', parent: '' },
];

describe('where-words', () => {
  it('should read the current choice back as the mode that says it', () => {
    expect(modeOf({ base: 'on', except_in: [], projects: [] })).toBe('everywhere');
    expect(modeOf({ base: 'on', except_in: ['a'], projects: [] })).toBe('except');
    expect(modeOf({ base: 'off', except_in: ['a'], projects: [] })).toBe('only');
    expect(modeOf({ base: 'off', except_in: [], projects: [] })).toBe('nowhere');
  });

  it('should send the ticks only for the modes that use them', () => {
    const ticked = new Set(['a', 'b']);
    expect(choiceOf('only', ticked)).toEqual({ base: 'off', except_in: ['a', 'b'] });
    expect(choiceOf('except', ticked)).toEqual({ base: 'on', except_in: ['a', 'b'] });
    expect(choiceOf('everywhere', ticked)).toEqual({ base: 'on', except_in: [] });
    expect(choiceOf('nowhere', ticked)).toEqual({ base: 'off', except_in: [] });
  });

  it('should know a choice that changes nothing, whatever order the ticks came in', () => {
    const where = { base: 'off' as const, except_in: ['a', 'b'], projects: [] };
    expect(sameChoice(where, { base: 'off', except_in: ['b', 'a'] })).toBe(true);
    expect(sameChoice(where, { base: 'off', except_in: ['a'] })).toBe(false);
    expect(sameChoice(where, { base: 'on', except_in: ['a', 'b'] })).toBe(false);
  });

  it('should find projects by name or folder, case ignored', () => {
    expect(matching(PROJECTS, '  ').length).toBe(3);
    expect(matching(PROJECTS, 'EXEC').map((p) => p.name)).toEqual(['executive-eye']);
    expect(matching(PROJECTS, 'mckruz').map((p) => p.name)).toEqual(['executive-eye']);
    expect(matching(PROJECTS, 'zzz')).toEqual([]);
  });
});
