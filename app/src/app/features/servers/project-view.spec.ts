import { describe, expect, it } from 'vitest';
import { Server, ServerState, ServerTest } from '../../core/server-models';
import { cellText } from '../../shared/data-grid/grid-model';
import { groupServers } from './server-groups';
import {
  costText,
  entryActions,
  projectColumns,
  projectEntries,
  projectRows,
} from './project-view';

const A = 'C:\\code\\alpha';
const B = 'C:\\code\\beta';
const PROJECTS = [
  { path: A, name: 'alpha' },
  { path: B, name: 'beta' },
];
const NAMES = new Map(PROJECTS.map((p) => [p.path, p.name]));

function server(over: Partial<Server> = {}): Server {
  return {
    key: 'user:github',
    name: 'github',
    scope: 'user',
    plugin: null,
    project: null,
    source: 'C:\\Users\\me\\.claude.json',
    transport: 'stdio',
    command: 'npx',
    args: [],
    url: '',
    env_names: [],
    header_names: [],
    always_load: false,
    left: false,
    states: {},
    notes: [],
    changes: [],
    test: null,
    about: [],
    ...over,
  };
}

function tested(loaded: number): ServerTest {
  return {
    status: 'ok',
    latency_ms: 90,
    error: '',
    server_name: 'x',
    server_version: '1',
    protocol_version: '2025-06-18',
    tools: [],
    at_start: 0,
    all_tools: 0,
    loaded,
    at: '2026-12-15T10:00:00Z',
  };
}

const user = (name: string, states: Record<string, ServerState>, over: Partial<Server> = {}) =>
  server({ key: `user:${name}`, name, states, ...over });
const shared = (name: string, path: string, state: ServerState) =>
  server({
    key: `project:${path}:${name}`,
    name,
    scope: 'project',
    project: path,
    states: { [path]: state },
  });

describe('projectEntries', () => {
  it('should list each server once, by the copy that loads in the project', () => {
    const groups = groupServers([
      user('context7', { [A]: 'on', [B]: 'on' }),
      shared('context7', A, 'pending'),
    ]);
    const [entry] = projectEntries(groups, A);
    expect(entry.copy.scope).toBe('user');
    expect(entry.state).toBe('on');
    expect(entry.waiting?.server.scope).toBe('project');
  });

  it('should leave out servers that do not apply to the project and copies another copy replaces', () => {
    const groups = groupServers([
      user('github', { [A]: 'shadowed', [B]: 'on' }),
      server({
        key: 'local:a:github',
        name: 'github',
        scope: 'local',
        project: A,
        states: { [A]: 'on' },
      }),
      shared('only-beta', B, 'pending'),
    ]);
    const entries = projectEntries(groups, A);
    expect(entries.map((e) => [e.group.name, e.copy.scope])).toEqual([['github', 'local']]);
  });

  it('should put what waits on you first, then what runs, then what is off', () => {
    const groups = groupServers([
      user('a-on', { [A]: 'on' }),
      user('b-off', { [A]: 'off' }),
      shared('c-waits', A, 'pending'),
    ]);
    expect(projectEntries(groups, A).map((e) => e.group.name)).toEqual([
      'c-waits',
      'a-on',
      'b-off',
    ]);
  });
});

describe('entryActions', () => {
  it('should switch the loading copy in this project only', () => {
    const groups = groupServers([user('github', { [A]: 'on', [B]: 'on' })]);
    const [entry] = projectEntries(groups, A);
    expect(entryActions(entry, A)).toEqual([{ action: 'off', server: entry.copy, scope: A }]);
  });

  it('should offer approve and reject for a project copy that waits', () => {
    const groups = groupServers([shared('db', A, 'pending')]);
    const [entry] = projectEntries(groups, A);
    expect(entryActions(entry, A).map((a) => a.action)).toEqual(['approve', 'reject']);
  });

  it('should offer nothing for a server whose plugin is off here', () => {
    const groups = groupServers([
      server({
        key: 'plugin:x:s',
        name: 'plugin:x:s',
        scope: 'plugin',
        plugin: 'x',
        states: { [A]: 'plugin_off' },
      }),
    ]);
    expect(entryActions(projectEntries(groups, A)[0], A)).toEqual([]);
  });
});

describe('projectRows', () => {
  it('should count what starts in each project, what waits on you and the measured context', () => {
    const servers = [
      user('context7', { [A]: 'on', [B]: 'on' }, { test: tested(1795) }),
      user('github', { [A]: 'on', [B]: 'off' }),
      shared('context7', A, 'pending'),
      shared('db', B, 'pending'),
    ];
    const rows = projectRows(groupServers(servers), servers, PROJECTS, NAMES);
    expect(rows.map((r) => [r.name, r.starts, r.asks.map((a) => [a.text, a.urgent])])).toEqual([
      ['beta', 1, [['1 server waits for your approval', true]]],
      [
        'alpha',
        2,
        [['Optional: 1 server has its own version here. Yours runs until you choose.', false]],
      ],
    ]);
    const alpha = rows.find((r) => r.name === 'alpha')!;
    expect(costText(alpha.cost)).toBe('~1.8k tokens · 1 of 2 measured');
  });
});

describe('costText', () => {
  it('should say nothing is measured rather than show a number', () => {
    expect(costText({ tokens: 0, measured: 0, unmeasured: 3 })).toBe('Not measured yet');
    expect(costText({ tokens: 0, measured: 0, unmeasured: 0 })).toBe('Nothing starts here');
    expect(costText({ tokens: 900, measured: 2, unmeasured: 0 })).toBe('~900 tokens');
  });
});

describe('projectColumns', () => {
  const columns = projectColumns();
  const col = (id: string) => columns.find((c) => c.id === id)!;
  const servers = [
    user('context7', { [A]: 'on', [B]: 'on' }, { test: tested(1795) }),
    user('github', { [A]: 'on', [B]: 'off' }),
    shared('context7', A, 'pending'),
    shared('db', B, 'pending'),
  ];
  const [beta, alpha] = projectRows(groupServers(servers), servers, PROJECTS, NAMES);

  it('should have the project table’s columns, the name first and never hidden', () => {
    expect(columns.map((c) => c.header)).toEqual([
      'Project',
      'Servers that start',
      'Needs you',
      'Context at start',
    ]);
    expect(col('name').hideable).toBe(false);
  });

  it('should sort Servers that start by the count, most first', () => {
    expect(col('starts').firstDir).toBe('desc');
    expect([col('starts').value(alpha), col('starts').value(beta)]).toEqual([2, 1]);
  });

  it('should sort Needs you with servers waiting first and nothing to do last', () => {
    const calm = { ...alpha, asks: [] };
    expect([beta, alpha, calm].map((p) => col('needs').value(p))).toEqual([0, 1, null]);
    expect(cellText(col('needs'), beta)).toBe('1 server waits for your approval');
  });

  it('should sort Context at start by measured tokens, with nothing measured last', () => {
    expect(col('cost').firstDir).toBe('desc');
    expect([col('cost').value(alpha), col('cost').value(beta)]).toEqual([1795, 1795]);
    const unmeasured = { ...alpha, cost: { tokens: 0, measured: 0, unmeasured: 2 } };
    expect(col('cost').value(unmeasured)).toBeNull();
    expect(cellText(col('cost'), alpha)).toBe('~1.8k tokens · 1 of 2 measured');
  });
});
