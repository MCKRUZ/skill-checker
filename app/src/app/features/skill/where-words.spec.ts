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
    expect(modeOf({ base: 'on', except_in: [], rest: 'off', projects: [] })).toBe('everywhere');
    expect(modeOf({ base: 'on', except_in: ['a'], rest: 'off', projects: [] })).toBe('except');
    expect(modeOf({ base: 'off', except_in: ['a'], rest: 'off', projects: [] })).toBe('only');
    expect(modeOf({ base: 'off', except_in: [], rest: 'off', projects: [] })).toBe('nowhere');
    expect(modeOf({ base: 'off', except_in: [], rest: 'user', projects: [] })).toBe('user');
  });

  it('should send the ticks only for the modes that use them', () => {
    const ticked = new Set(['a', 'b']);
    expect(choiceOf('only', ticked, 'off')).toEqual({
      base: 'off',
      except_in: ['a', 'b'],
      rest: 'off',
    });
    expect(choiceOf('except', ticked, 'off')).toEqual({
      base: 'on',
      except_in: ['a', 'b'],
      rest: 'off',
    });
    expect(choiceOf('everywhere', ticked, 'off')).toEqual({
      base: 'on',
      except_in: [],
      rest: 'off',
    });
    expect(choiceOf('nowhere', ticked, 'off')).toEqual({
      base: 'off',
      except_in: [],
      rest: 'off',
    });
  });

  it('should know a choice that changes nothing, whatever order the ticks came in', () => {
    const where = {
      base: 'off' as const,
      except_in: ['a', 'b'],
      rest: 'off' as const,
      projects: [],
    };
    expect(sameChoice(where, { base: 'off', except_in: ['b', 'a'], rest: 'off' })).toBe(true);
    expect(sameChoice(where, { base: 'off', except_in: ['a'], rest: 'off' })).toBe(false);
    expect(sameChoice(where, { base: 'on', except_in: ['a', 'b'], rest: 'off' })).toBe(false);
  });

  it('should ask for user-only in its own mode, and in a picking mode only when chosen there', () => {
    const ticked = new Set(['a']);
    expect(choiceOf('user', ticked, 'off')).toEqual({ base: 'off', except_in: [], rest: 'user' });
    expect(choiceOf('only', ticked, 'user').rest).toBe('user');
    expect(choiceOf('except', ticked, 'user').rest).toBe('user');
    expect(choiceOf('nowhere', ticked, 'user').rest).toBe('off');
    expect(choiceOf('everywhere', ticked, 'user').rest).toBe('off');
  });

  it('should tell off from user-only, and never call a mix of the two unchanged', () => {
    const where = (rest: 'off' | 'user' | 'mixed') =>
      ({ base: 'off', except_in: ['a'], rest, projects: [] }) as const;
    const off = { base: 'off', except_in: ['a'], rest: 'off' } as const;
    const user = { ...off, rest: 'user' } as const;
    expect([sameChoice(where('off'), off), sameChoice(where('off'), user)]).toEqual([true, false]);
    expect([sameChoice(where('user'), user), sameChoice(where('user'), off)]).toEqual([
      true,
      false,
    ]);
    expect([sameChoice(where('mixed'), off), sameChoice(where('mixed'), user)]).toEqual([
      false,
      false,
    ]);
    const on = { base: 'on', except_in: [], rest: 'off', projects: [] } as const;
    expect(sameChoice(on, { base: 'on', except_in: [], rest: 'user' })).toBe(true);
  });

  it('should find projects by name or folder, case ignored', () => {
    expect(matching(PROJECTS, '  ').length).toBe(3);
    expect(matching(PROJECTS, 'EXEC').map((p) => p.name)).toEqual(['executive-eye']);
    expect(matching(PROJECTS, 'mckruz').map((p) => p.name)).toEqual(['executive-eye']);
    expect(matching(PROJECTS, 'zzz')).toEqual([]);
  });
});
