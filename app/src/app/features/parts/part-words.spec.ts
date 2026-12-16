import { describe, expect, it } from 'vitest';
import { PartInfo } from '../../core/part-models';
import { cellText, displayed } from '../../shared/data-grid/grid-model';
import {
  KIND_WORDS,
  PART_GROUPERS,
  PART_SORT,
  fieldRows,
  headline,
  inNameOrder,
  matchesSearch,
  partColumns,
  replacedText,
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

describe('the table', () => {
  const heads = (items: readonly PartInfo[]) =>
    displayed(inNameOrder(items), PART_GROUPERS, new Set(), (p) => p.file).map((i) =>
      i.kind === 'group' ? `${i.depth}:${i.title}` : i.row.name,
    );

  it('should group yours, then projects, then plugins, each project or plugin on its own, and leave empty groups out', () => {
    expect(
      heads([
        part('z', { scope: 'plugin', plugin: 'p@m' }),
        part('c', { scope: 'project', project_name: 'beta' }),
        part('b', { scope: 'project', project_name: 'alpha' }),
        part('a', { scope: 'project', project_name: 'beta' }),
      ]),
    ).toEqual(['0:In projects', '1:alpha', 'b', '1:beta', 'a', 'c', '0:From plugins', '1:p', 'z']);
    expect(heads([part('b'), part('a')])).toEqual(['0:Yours', 'a', 'b']);
  });

  it('should colour each band as the Skills page does and explain it', () => {
    const [scope] = PART_GROUPERS;
    expect(['user', 'project', 'plugin'].map((k) => scope.tone!(k))).toEqual([
      'blue',
      'green',
      'violet',
    ]);
    expect(scope.text!('user')).toBe('In your own folder, so they load in every project.');
  });

  it('should list the rows by the name they show, A to Z, and open sorted by name', () => {
    const rows = inNameOrder([part('b'), part('', { file: 'C:\\a\\Z.md' }), part('a')]);
    expect(rows.map(title)).toEqual(['a', 'b', 'Z.md']);
    expect(PART_SORT).toEqual({ id: 'name', desc: false });
  });

  it('should show the name, where it comes from and whether it loads, problems first', () => {
    const cols = partColumns();
    expect(cols.map((c) => [c.id, c.header, c.fold ?? '', c.filter ?? 'text'])).toEqual([
      ['name', 'Name', '', 'text'],
      ['where', 'Where', 'wide', 'choice'],
      ['state', 'Loads', '', 'choice'],
    ]);
    expect(cols[0].hideable).toBe(false);
    const [name, where, state] = cols;
    const cmd = part('go', { kind: 'commands', scope: 'project', project_name: 'billing' });
    expect([cellText(name, cmd), cellText(where, cmd), cellText(state, cmd)]).toEqual([
      '/go',
      'billing',
      'Loads',
    ]);
    const rank = (p: PartInfo) => state.value(p) as number;
    expect(rank(part(''))).toBeLessThan(rank(part('a', { scope: 'plugin', plugin_on: false })));
    expect(rank(part('a', { scope: 'plugin', plugin_on: false }))).toBeLessThan(rank(part('a')));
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
