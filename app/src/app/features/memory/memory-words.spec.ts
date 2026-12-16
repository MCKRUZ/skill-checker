import { describe, expect, it } from 'vitest';
import { MemoryItem } from '../../core/memory-models';
import {
  headline,
  kindWords,
  loadsText,
  matchesSearch,
  sections,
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

  it('should group by whose file it is, a project’s instructions before its rules', () => {
    const got = sections([
      memory({ kind: 'rule', name: 'z.md', scope: 'project', project_name: 'api' }),
      memory({ name: 'CLAUDE.local.md', scope: 'local', project_name: 'api' }),
      memory({ kind: 'auto', name: 'MEMORY.md', scope: 'project', project_name: 'api' }),
      memory(),
    ]);
    expect(got.map((s) => s.scope)).toEqual(['user', 'project', 'auto']);
    expect(got[1].items.map((m) => m.name)).toEqual(['CLAUDE.local.md', 'z.md']);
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
