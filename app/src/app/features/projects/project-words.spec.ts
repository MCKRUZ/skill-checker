import { describe, expect, it } from 'vitest';
import { ProjectInfo } from '../../core/project-models';
import {
  differsLine,
  loadsLine,
  matchesSearch,
  recency,
  sections,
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
    plugins_differ: [],
    plugins_own: [],
    servers_on: [],
    memory: [],
    settings: [],
    ...over,
  };
}

describe('project words', () => {
  it('should sort projects by how recently Claude Code logged a session', () => {
    expect(recency(project('a'), NOW)).toBe('recent');
    expect(recency(project('b', { last_used: '2026-10-01T09:00:00+00:00' }), NOW)).toBe('older');
    expect(recency(project('c', { last_used: null }), NOW)).toBe('none');
    const secs = sections(
      [
        project('a'),
        project('c', { last_used: null }),
        project('b', { last_used: '2026-10-01T09:00:00Z' }),
      ],
      NOW,
    );
    expect(secs.map((s) => [s.recency, s.projects.map((p) => p.name)])).toEqual([
      ['recent', ['a']],
      ['older', ['b']],
      ['none', ['c']],
    ]);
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
