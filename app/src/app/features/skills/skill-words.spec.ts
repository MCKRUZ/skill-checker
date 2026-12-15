import { InventorySkill } from '../../core/skill-inventory-models';
import {
  isOff,
  loadsEverywhere,
  matchesSearch,
  offSomewhere,
  onLine,
  placeOf,
  runsText,
  sections,
  sourceLine,
} from './skill-words';

export function skill(name: string, over: Partial<InventorySkill> = {}): InventorySkill {
  return {
    ref: `C:\\Users\\u\\.claude\\skills#${name}`,
    name,
    description: `What ${name} does`,
    tokens: 20,
    path: `C:\\Users\\u\\.claude\\skills\\${name}`,
    applies: 'global',
    via: 'own',
    plugin: '',
    repo: '',
    linked_from: '',
    project: '',
    project_name: '',
    switch: { state: 'on', off_in: [], on_in: [] },
    plugin_on: null,
    plugin_differs: [],
    board_id: `id-${name}`,
    verdict: null,
    checked_at: null,
    usage: null,
    install: null,
    ...over,
  };
}

const project = (name: string, projectName: string, state: 'on' | 'off' = 'on') =>
  skill(name, {
    applies: 'project',
    via: 'project',
    project: `C:\\R\\${projectName}`,
    project_name: projectName,
    switch: { state, off_in: state === 'off' ? [projectName] : [], on_in: [] },
  });
const plugin = (name: string, on: boolean, differs: string[] = []) =>
  skill(name, {
    via: 'plugin',
    plugin: 'design@m',
    switch: null,
    plugin_on: on,
    plugin_differs: differs,
  });

describe('skill words', () => {
  it('should sort each skill into where it comes from', () => {
    expect(
      [
        skill('a'),
        project('b', 'web'),
        plugin('c', true),
        skill('d', { via: 'claude_ai', switch: null }),
      ].map(placeOf),
    ).toEqual(['yours', 'project', 'plugin', 'claude_ai']);
  });

  it('should name where a skill came from in the board’s words', () => {
    expect(sourceLine(skill('a', { via: 'pack', repo: 'owner/pack' }))).toBe(
      'Skill pack: owner/pack',
    );
    expect(sourceLine(plugin('c', true))).toBe('Plugin: design');
  });

  it('should say where a personal skill is on, naming up to two projects', () => {
    expect(onLine(skill('a'), 9)).toBe('On everywhere');
    const some = (off: string[]) =>
      skill('a', { switch: { state: 'some', off_in: off, on_in: [] } });
    expect(onLine(some(['web']), 9)).toBe('Off in web');
    expect(onLine(some(['web', 'api']), 9)).toBe('Off in web and api');
    expect(onLine(some(['web', 'api', 'docs']), 9)).toBe('Off in 3 of 9 projects');
    const off = (on: string[]) => skill('a', { switch: { state: 'off', off_in: [], on_in: on } });
    expect(onLine(off([]), 9)).toBe('Off everywhere');
    expect(onLine(off(['web']), 9)).toBe('Off, except in web');
  });

  it('should say a project skill is on or off in its own project', () => {
    expect(onLine(project('b', 'Billing\\src'), 9)).toBe('On in Billing\\src');
    expect(onLine(project('b', 'web', 'off'), 9)).toBe('Off in web');
  });

  it('should say a plugin skill follows its plugin', () => {
    expect(onLine(plugin('c', true), 9)).toBe('On with its plugin');
    expect(onLine(plugin('c', true, ['web']), 9)).toBe('On, except in web (plugin off there)');
    expect(onLine(plugin('c', false), 9)).toBe('Off: its plugin is off');
    expect(onLine(plugin('c', false, ['web']), 9)).toBe('Plugin off, except in web');
  });

  it('should tell off everywhere from off somewhere', () => {
    const offAll = skill('a', { switch: { state: 'off', off_in: [], on_in: [] } });
    const some = skill('a', { switch: { state: 'some', off_in: ['web'], on_in: [] } });
    expect([isOff(offAll), offSomewhere(offAll)]).toEqual([true, true]);
    expect([isOff(some), offSomewhere(some)]).toEqual([false, true]);
    expect([isOff(skill('a')), offSomewhere(skill('a'))]).toEqual([false, false]);
    expect([isOff(plugin('c', false)), offSomewhere(plugin('c', true, ['web']))]).toEqual([
      true,
      true,
    ]);
  });

  it('should count runs only for skills on the board', () => {
    expect(runsText(skill('a', { board_id: null }))).toBe('—');
    expect(runsText(skill('a'))).toBe('0');
  });

  it('should count what loads in every session: not project skills, not skills that are off', () => {
    expect(loadsEverywhere(skill('a'))).toBe(true);
    expect(loadsEverywhere(project('b', 'web'))).toBe(false);
    expect(loadsEverywhere(plugin('c', false))).toBe(false);
  });

  it('should search names, descriptions, projects and plugins', () => {
    expect(matchesSearch(skill('tidy'), 'TID')).toBe(true);
    expect(matchesSearch(skill('tidy'), 'what tidy')).toBe(true);
    expect(matchesSearch(project('b', 'Billing'), 'billing')).toBe(true);
    expect(matchesSearch(plugin('c', true), 'design')).toBe(true);
    expect(matchesSearch(skill('tidy'), 'nope')).toBe(false);
  });

  it('should group skills by where they come from, project skills by project', () => {
    const got = sections([
      project('z', 'web'),
      skill('b'),
      project('y', 'api'),
      skill('a'),
      plugin('c', true),
    ]);
    expect(got.map((s) => [s.place, s.count])).toEqual([
      ['yours', 2],
      ['project', 2],
      ['plugin', 1],
    ]);
    expect(got[0].groups[0].skills.map((s) => s.name)).toEqual(['a', 'b']);
    expect(got[1].groups.map((g) => [g.label, g.skills.map((s) => s.name)])).toEqual([
      ['api', ['y']],
      ['web', ['z']],
    ]);
  });
});
