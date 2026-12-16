import { describe, expect, it } from 'vitest';
import { MemoryItem } from '../../core/memory-models';
import { cellText, displayed } from '../../shared/data-grid/grid-model';
import {
  MEMORY_GROUPERS,
  headline,
  inPlaceOrder,
  kindWords,
  loadsText,
  matchesSearch,
  memoryColumns,
  sizeNote,
  stateOf,
  whereText,
} from './memory-words';

export function memory(over: Partial<MemoryItem> = {}): MemoryItem {
  return {
    kind: 'memory',
    name: 'CLAUDE.md',
    file: 'C:/home/.claude/CLAUDE.md',
    scope: 'user',
    project: '',
    project_name: '',
    lines: 40,
    tokens: 500,
    paths: [],
    imports: [],
    problems: [],
    topics: 0,
    off: '',
    editable: true,
    ...over,
  };
}

describe('memory words', () => {
  it('should say what each file is and where it applies', () => {
    expect(kindWords(memory({ kind: 'rule' }))).toBe('A rule');
    expect(kindWords(memory({ scope: 'local' }))).toBe('Instructions for this computer only');
    expect(whereText(memory())).toBe('Yours, in every project');
    expect(whereText(memory({ scope: 'local', project_name: 'api' }))).toBe(
      'api, this computer only',
    );
  });

  it('should say when each file loads, off before problems before patterns', () => {
    expect(stateOf(memory({ off: 'excluded', problems: ['x'] })).text).toBe(
      'Off: excluded in settings',
    );
    expect(stateOf(memory({ problems: ['x'] })).tone).toBe('warn');
    expect(stateOf(memory({ kind: 'rule', paths: ['**/*.ts'] })).text).toBe('With matching files');
    expect(stateOf(memory({ kind: 'auto', lines: 300 })).text).toBe('First 200 lines load');
    expect(stateOf(memory())).toEqual({ text: 'Every session', tone: 'good' });
  });

  it('should explain loading in full, with auto memory’s other notes', () => {
    expect(loadsText(memory({ kind: 'auto', topics: 3 }))).toContain(
      'Its 3 other notes are read when needed.',
    );
    expect(loadsText(memory({ kind: 'rule', paths: ['a/**'] }))).toContain('files that match');
    expect(loadsText(memory({ off: 'auto_memory_off' }))).toContain('autoMemoryEnabled');
  });

  it('should note a CLAUDE.md longer than the docs suggest, and only that', () => {
    expect(sizeNote(memory({ lines: 250 }))).toContain('250 lines');
    expect(sizeNote(memory({ lines: 200 }))).toBe('');
    expect(sizeNote(memory({ kind: 'auto', lines: 900 }))).toBe('');
  });

  it('should sum up whose files there are', () => {
    expect(
      headline([
        memory(),
        memory({ scope: 'project' }),
        memory({ kind: 'auto', scope: 'project' }),
      ]),
    ).toBe('You have 1 file of your own, projects have 1, and Claude keeps notes in 1 project.');
  });

  it('should find files by name, project or pattern', () => {
    expect(matchesSearch(memory({ kind: 'rule', paths: ['src/**/*.ts'] }), '*.ts')).toBe(true);
    expect(matchesSearch(memory({ project_name: 'billing' }), 'BILL')).toBe(true);
    expect(matchesSearch(memory(), 'nothing')).toBe(false);
  });
});

describe('the memory table', () => {
  const heads = (items: readonly MemoryItem[]) =>
    displayed(inPlaceOrder(items), MEMORY_GROUPERS, new Set(), (m) => m.file).map((i) =>
      i.kind === 'group' ? `${i.depth}:${i.title}` : i.row.name,
    );

  it('should group by whose file it is, each project on its own, its instructions before its rules', () => {
    expect(
      heads([
        memory({ kind: 'rule', name: 'z.md', file: 'z', scope: 'project', project_name: 'api' }),
        memory({ kind: 'rule', name: 'a.md', file: 'a', scope: 'project', project_name: 'api' }),
        memory({ name: 'CLAUDE.local.md', file: 'l', scope: 'local', project_name: 'api' }),
        memory({ name: 'CLAUDE.md', file: 'w', scope: 'project', project_name: 'web' }),
        memory({
          kind: 'auto',
          name: 'MEMORY.md',
          file: 'n',
          scope: 'project',
          project_name: 'api',
        }),
        memory({ file: 'u' }),
        memory({ scope: 'managed', file: 'o' }),
      ]),
    ).toEqual([
      '0:Yours',
      'CLAUDE.md',
      '0:In projects',
      '1:api',
      'CLAUDE.local.md',
      'a.md',
      'z.md',
      '1:web',
      'CLAUDE.md',
      '0:Claude’s own notes',
      '1:api',
      'MEMORY.md',
      '0:From your organization',
      'CLAUDE.md',
    ]);
    expect(heads([memory({ file: 'b' })])).toEqual(['0:Yours', 'CLAUDE.md']);
  });

  it('should colour each band and explain it', () => {
    const [scope] = MEMORY_GROUPERS;
    expect(['user', 'project', 'auto', 'managed'].map((k) => scope.tone!(k))).toEqual([
      'blue',
      'green',
      'violet',
      'orange',
    ]);
    expect(scope.text!('user')).toBe(
      'Your own instructions and rules; they load in every project.',
    );
  });

  it('should show the file, where it applies and when it loads, problems first', () => {
    const cols = memoryColumns();
    expect(cols.map((c) => [c.id, c.header, c.fold ?? '', c.filter ?? 'text'])).toEqual([
      ['name', 'File', '', 'text'],
      ['where', 'Where', 'wide', 'choice'],
      ['state', 'Loads', '', 'choice'],
    ]);
    expect(cols[0].hideable).toBe(false);
    const [name, where, state] = cols;
    const rule = memory({ kind: 'rule', name: 'style.md', scope: 'project', project_name: 'api' });
    expect([cellText(name, rule), cellText(where, rule), cellText(state, rule)]).toEqual([
      'style.md',
      'api',
      'Every session',
    ]);
    const rank = (m: MemoryItem) => state.value(m) as number;
    expect(rank(memory({ problems: ['x'] }))).toBeLessThan(rank(memory({ off: 'excluded' })));
    expect(rank(memory({ off: 'excluded' }))).toBeLessThan(rank(memory()));
  });
});
