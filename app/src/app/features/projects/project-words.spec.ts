import { describe, expect, it } from 'vitest';
import { ProjectInfo } from '../../core/project-models';
import { cellText, displayed } from '../../shared/data-grid/grid-model';
import {
  PROJECT_GROUPERS,
  differsLine,
  loadsLine,
  matchesSearch,
  projectColumns,
  recency,
  whenText,
} from './project-words';

const NOW = Date.parse('2026-12-16T12:00:00Z');

export function project(name: string, over: Partial<ProjectInfo> = {}): ProjectInfo {
  return {
    path: `C:\\repos\\${name}`,
    name,
    last_used: '2026-12-16T09:00:00+00:00',
    skills: [],
    skills_off: [],
    skills_user: [],
    skills_on: [],
    plugins_differ: [],
    plugins_own: [],
    servers_on: [],
    memory: [],
    settings: [],
    ...over,
  };
}

describe('project words', () => {
  it('should band projects by how recently Claude Code logged a session, newest first in each', () => {
    expect(recency(project('a'), NOW)).toBe('recent');
    expect(recency(project('b', { last_used: '2026-10-01T09:00:00+00:00' }), NOW)).toBe('older');
    expect(recency(project('c', { last_used: null }), NOW)).toBe('none');
    const ago = (hours: number) => new Date(Date.now() - hours * 3_600_000).toISOString();
    const rows = [
      project('c', { last_used: null }),
      project('b', { last_used: ago(24 * 60) }),
      project('a2', { last_used: ago(1) }),
      project('a1', { last_used: ago(2) }),
    ];
    const items = displayed(rows, PROJECT_GROUPERS, new Set(), (p) => p.name);
    expect(items.map((i) => (i.kind === 'group' ? `[${i.title}]` : i.key))).toEqual([
      '[Used in the last 30 days]',
      'a2',
      'a1',
      '[Used before that]',
      'b',
      '[No session logs kept]',
      'c',
    ]);
    const tones = items.flatMap((i) => (i.kind === 'group' ? [i.tone] : []));
    expect(tones).toEqual(['green', 'blue', '']);
  });

  it('should give the table a name, last-used and differs column', () => {
    const cols = projectColumns();
    expect(cols.map((c) => [c.id, c.header, c.firstDir ?? 'asc', c.fold ?? ''])).toEqual([
      ['name', 'Project', 'asc', ''],
      ['last', 'Last used', 'desc', 'wide'],
      ['differs', 'Differs here', 'desc', ''],
    ]);
    const [name, last, differs] = cols;
    expect(name.hideable).toBe(false);
    const never = project('n', { last_used: null });
    const lately = project('l', { skills_off: ['tdd'], plugins_differ: [{ id: 'p@m', on: true }] });
    expect(last.value(never)).toBeNull();
    expect(last.value(lately)).toBe(Date.parse(lately.last_used!));
    expect(cellText(last, never)).toBe('No session logs kept');
    expect(differs.value(never)).toBe(0);
    expect(differs.value(lately)).toBe(2);
    expect(cellText(differs, never)).toBe('Nothing');
    expect(cellText(differs, lately)).toBe('1 skill off · 1 plugin on');
  });

  it('should say when in everyday words', () => {
    expect(whenText(null, NOW)).toBe('No session logs kept');
    expect(whenText('2026-12-16T01:00:00', NOW)).toBe('Today');
    expect(whenText('2026-12-15T12:00:00', NOW)).toBe('Yesterday');
    expect(whenText('2026-12-10T12:00:00', NOW)).toBe('6 days ago');
  });

  it('should say what loads only here, always naming its MCP servers', () => {
    expect(loadsLine(project('a', { skills: ['x', 'y'], servers_on: ['gh'] }))).toBe(
      '2 own skills · 1 MCP server',
    );
    expect(loadsLine(project('a', { plugins_own: ['p@m'] }))).toBe('1 own plugin · 0 MCP servers');
  });

  it('should say how it differs from everywhere else, or nothing', () => {
    expect(differsLine(project('a'))).toBe('');
    expect(
      differsLine(
        project('a', {
          skills_off: ['tdd'],
          plugins_differ: [
            { id: 'p@m', on: false },
            { id: 'q@m', on: false },
            { id: 'r@m', on: true },
          ],
        }),
      ),
    ).toBe('1 skill off · 2 plugins off · 1 plugin on');
  });

  it('should count a skill that is on only here as a difference', () => {
    const p = project('a', { skills_on: ['tdd'], skills_user: ['e2e'] });
    expect(differsLine(p)).toBe('1 skill on · 1 skill user-only');
    expect(
      projectColumns()
        .find((c) => c.id === 'differs')!
        .value(p),
    ).toBe(2);
  });

  it('should find a project by its name, folder, skills or servers', () => {
    const p = project('billing', { skills: ['ledger'], servers_on: ['github'] });
    expect(['bill', 'REPOS', 'ledg', 'git', ''].map((t) => matchesSearch(p, t))).toEqual([
      true,
      true,
      true,
      true,
      true,
    ]);
    expect(matchesSearch(p, 'nope')).toBe(false);
  });
});
