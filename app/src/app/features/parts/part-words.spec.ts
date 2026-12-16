import { describe, expect, it } from 'vitest';
import { PartInfo } from '../../core/part-models';
import {
  KIND_WORDS,
  fieldRows,
  headline,
  matchesSearch,
  replacedText,
  sections,
  stateOf,
  title,
  whereText,
} from './part-words';

export function part(name: string, over: Partial<PartInfo> = {}): PartInfo {
  return {
    kind: 'agents',
    name,
    description: `What ${name} does`,
    tokens: 10,
    file: `C:\\Users\\u\\.claude\\agents\\${name || 'README'}.md`,
    scope: 'user',
    project: '',
    project_name: '',
    plugin: '',
    plugin_on: null,
    plugin_differs: [],
    fields: {},
    problems: [],
    replaced_by: '',
    replaced_in: [],
    editable: true,
    ...over,
  };
}

describe('title', () => {
  it('should show a command with its slash and a nameless agent file by its file name', () => {
    expect(title(part('frontend:component', { kind: 'commands' }))).toBe('/frontend:component');
    expect(title(part('planner'))).toBe('planner');
    expect(title(part(''))).toBe('README.md');
  });
});

describe('stateOf', () => {
  it('should say why something does not load, most serious first', () => {
    expect(stateOf(part(''))).toEqual({ text: 'Not loaded: no name', tone: 'warn' });
    expect(stateOf(part('a', { problems: ['x'] })).tone).toBe('warn');
    expect(stateOf(part('a', { scope: 'plugin', plugin_on: false })).text).toBe('Plugin off');
    expect(
      stateOf(part('a', { scope: 'plugin', plugin_on: false, plugin_differs: ['proj'] })).text,
    ).toBe('Plugin on in 1 project');
    expect(stateOf(part('a', { replaced_by: 'skill' })).text).toBe('A skill runs instead');
    expect(stateOf(part('a', { replaced_by: 'project', replaced_in: ['x', 'y'] })).text).toBe(
      'Replaced in 2 projects',
    );
    expect(stateOf(part('a'))).toEqual({ text: 'Loads', tone: 'good' });
  });
});

describe('replacedText', () => {
  it('should name what runs instead and where', () => {
    expect(replacedText(part('rev', { replaced_by: 'project', replaced_in: ['proj-a'] }))).toBe(
      'The project’s own agent rev runs instead in proj-a.',
    );
    expect(
      replacedText(part('own', { kind: 'commands', replaced_by: 'skill', replaced_in: ['b'] })),
    ).toBe('A skill named own runs instead in b.');
    expect(replacedText(part('own', { replaced_by: 'skill' }))).toContain('runs the skill instead');
    expect(replacedText(part('a'))).toBe('');
  });
});

describe('whereText', () => {
  it('should say whose it is', () => {
    expect(whereText(part('a'))).toBe('Yours, in every project');
    expect(whereText(part('a', { scope: 'project', project_name: 'billing' }))).toBe('billing');
    expect(whereText(part('a', { scope: 'plugin', plugin: 'p@m', project_name: 'x' }))).toBe(
      'p@m, for x',
    );
  });
});

describe('fieldRows', () => {
  it('should label known fields in plain words and show lists and yes/no', () => {
    expect(
      fieldRows({
        model: 'sonnet',
        tools: ['Read', 'Grep'],
        'disable-model-invocation': true,
        odd: 3,
      }),
    ).toEqual([
      { label: 'Model', value: 'sonnet' },
      { label: 'Tools it may use', value: 'Read, Grep' },
      { label: 'Only you can start it', value: 'Yes' },
      { label: 'odd', value: '3' },
    ]);
  });
});

describe('sections and search', () => {
  it('should group yours, then projects, then plugins, sorted, and leave empty groups out', () => {
    const s = sections([
      part('z', { scope: 'plugin', plugin: 'p@m' }),
      part('b', { scope: 'project', project_name: 'beta' }),
      part('a', { scope: 'project', project_name: 'alpha' }),
    ]);
    expect(s.map((x) => x.title)).toEqual(['In projects', 'From plugins']);
    expect(s[0].items.map((p) => p.name)).toEqual(['a', 'b']);
  });

  it('should search names, descriptions, projects, plugins and file names', () => {
    expect(matchesSearch(part('planner'), 'PLAN')).toBe(true);
    expect(matchesSearch(part('a', { project_name: 'billing' }), 'bill')).toBe(true);
    expect(matchesSearch(part(''), 'readme')).toBe(true);
    expect(matchesSearch(part('a'), 'zzz')).toBe(false);
  });

  it('should count yours, the projects with their own, and what plugins bring', () => {
    const items = [
      part('a'),
      part(''),
      part('b', { scope: 'project', project: 'C:\\p' }),
      part('c', { scope: 'project', project: 'C:\\p' }),
      part('d', { scope: 'plugin' }),
    ];
    expect(headline(items, KIND_WORDS.agents)).toBe(
      'You have 1 agent of your own, 1 project has its own, and plugins bring 1.',
    );
  });
});
