import { describe, expect, it } from 'vitest';
import { Server, ServerState, ServerTest } from '../../core/server-models';
import { cellText } from '../../shared/data-grid/grid-model';
import {
  STATUS_GROUPERS,
  copyLabel,
  groupCost,
  groupNotes,
  groupServers,
  needsYou,
  runsIn,
  serverColumns,
  serverRow,
  statusOf,
} from './server-groups';

const A = 'C:\\code\\alpha';
const B = 'C:\\code\\beta';
const C = 'C:\\code\\gamma';
const D = 'C:\\code\\delta';
const NAMES = new Map([
  [A, 'alpha'],
  [B, 'beta'],
  [C, 'gamma'],
  [D, 'delta'],
]);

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

function tested(over: Partial<ServerTest> = {}): ServerTest {
  return {
    status: 'ok',
    latency_ms: 90,
    error: '',
    server_name: 'github',
    server_version: '1.0.0',
    protocol_version: '2025-06-18',
    tools: [],
    at_start: 300,
    all_tools: 2000,
    loaded: 1200,
    at: '2026-12-15T10:00:00Z',
    ...over,
  };
}

function all(state: ServerState, ...except: [string, ServerState][]): Record<string, ServerState> {
  return {
    ...Object.fromEntries([A, B, C, D].map((p) => [p, state])),
    ...Object.fromEntries(except),
  };
}

const user = (over: Partial<Server> = {}) => server({ states: all('on'), ...over });
const local = (path: string, state: ServerState, over: Partial<Server> = {}) =>
  server({
    key: `local:${path}:github`,
    scope: 'local',
    project: path,
    states: { [path]: state },
    ...over,
  });
const shared = (path: string, state: ServerState, over: Partial<Server> = {}) =>
  server({
    key: `project:${path}:github`,
    scope: 'project',
    project: path,
    states: { [path]: state },
    ...over,
  });

describe('groupServers', () => {
  it('should put every copy with the same name on one row', () => {
    const groups = groupServers([
      user(),
      local(A, 'on'),
      server({ key: 'user:context7', name: 'context7', states: all('on') }),
      shared(B, 'pending'),
    ]);
    expect(groups.map((g) => [g.name, g.copies.length])).toEqual([
      ['github', 3],
      ['context7', 1],
    ]);
  });

  it('should sort rows by their most urgent copy, then by name', () => {
    const groups = groupServers([
      server({ key: 'user:a', name: 'a', states: all('on') }),
      server({ key: 'user:z', name: 'z', states: all('on') }),
      server({
        key: 'project:z',
        name: 'z',
        scope: 'project',
        project: A,
        states: { [A]: 'pending' },
      }),
      server({ key: 'user:m', name: 'm', test: tested({ status: 'failed' }) }),
    ]);
    expect(groups.map((g) => g.name)).toEqual(['m', 'z', 'a']);
  });

  it('should open on the copy that runs in the most projects, not a waiting one that runs nowhere', () => {
    // A test of the first copy is what the row shows and what the totals count, so it must be a running copy.
    const [group] = groupServers([local(A, 'on'), user(), shared(B, 'pending')]);
    expect(group.copies.map((c) => c.scope)).toEqual(['user', 'local', 'project']);
  });
});

describe('runsIn', () => {
  it('should say every project when a local copy wins in one project and yours runs in the rest', () => {
    const [group] = groupServers([user({ states: all('on', [A, 'shadowed']) }), local(A, 'on')]);
    expect(runsIn(group, NAMES)).toBe('Every project');
  });

  it('should not say every project when yours is turned off in one', () => {
    const [group] = groupServers([user({ states: all('on', [A, 'off']) })]);
    expect(runsIn(group, NAMES)).toBe('3 of 4 projects');
  });

  it('should name the projects when it runs in one or two', () => {
    expect(runsIn(groupServers([local(B, 'on')])[0], NAMES)).toBe('beta');
    expect(runsIn(groupServers([local(B, 'on'), shared(A, 'on')])[0], NAMES)).toBe(
      'alpha and beta',
    );
  });

  it('should say nowhere when no copy runs anywhere', () => {
    const [group] = groupServers([shared(A, 'pending'), shared(B, 'pending')]);
    expect(runsIn(group, NAMES)).toBe('Nowhere');
  });

  it('should say why when the only reason is that its plugin is off', () => {
    const [group] = groupServers([
      server({ key: 'plugin:x:github', scope: 'plugin', plugin: 'x', states: all('plugin_off') }),
    ]);
    expect(runsIn(group, NAMES)).toBe('Nowhere: its plugin is off');
  });
});

describe('needsYou', () => {
  it('should ask for nothing when no project is waiting for approval', () => {
    expect(needsYou(groupServers([user()])[0], NAMES)).toEqual([]);
  });

  it('should ask urgently where nothing runs until you decide', () => {
    expect(needsYou(groupServers([shared(C, 'pending')])[0], NAMES)).toEqual([
      { text: 'Approve or reject in gamma', urgent: true },
    ]);
    const [two] = groupServers([shared(A, 'pending'), shared(B, 'pending')]);
    expect(needsYou(two, NAMES)).toEqual([
      { text: 'Approve or reject in 2 projects', urgent: true },
    ]);
  });

  it('should ask gently where your own copy runs in the meantime', () => {
    const [group] = groupServers([user(), shared(C, 'pending'), shared(D, 'pending')]);
    expect(needsYou(group, NAMES)).toEqual([
      {
        text: 'Optional: 2 projects have their own version. Yours runs there until you choose.',
        urgent: false,
      },
    ]);
  });

  it('should keep the two kinds apart when a server has both', () => {
    const [group] = groupServers([
      user({ states: all('on', [A, 'off']) }),
      shared(A, 'pending'),
      shared(B, 'pending'),
    ]);
    expect(needsYou(group, NAMES)).toEqual([
      { text: 'Approve or reject in alpha', urgent: true },
      {
        text: 'Optional: beta has its own version. Yours runs there until you choose.',
        urgent: false,
      },
    ]);
  });
});

describe('groupNotes', () => {
  it('should count problems, failed tests and review notes across every copy', () => {
    const [group] = groupServers([
      user({ notes: [{ level: 'review', code: 'unpinned_package', text: '' }] }),
      local(A, 'on', {
        notes: [{ level: 'problem', code: 'secret_in_config', text: '' }],
        test: tested({ status: 'timed_out' }),
      }),
    ]);
    expect(groupNotes(group)).toEqual({
      problems: 2,
      reviews: 1,
      text: '2 problems, 1 setup note to read',
    });
  });

  it('should be empty for a clean server', () => {
    expect(groupNotes(groupServers([user()])[0]).text).toBe('');
  });
});

describe('statusOf', () => {
  const statusOfOnly = (...copies: Server[]) => statusOf(groupServers(copies)[0]);

  it('should need you when a project runs nothing of it until you approve or reject', () => {
    expect(statusOfOnly(shared(C, 'pending'))).toBe('needs');
  });

  it('should need you when it waits in one project even though it runs in the others', () => {
    expect(statusOfOnly(user({ states: all('on', [A, 'off']) }), shared(A, 'pending'))).toBe(
      'needs',
    );
  });

  it('should need you when a copy has a problem or its last test failed', () => {
    expect(
      statusOfOnly(user({ notes: [{ level: 'problem', code: 'secret_in_config', text: '' }] })),
    ).toBe('needs');
    expect(statusOfOnly(user({ test: tested({ status: 'timed_out' }) }))).toBe('needs');
  });

  it('should be running, not needing you, when only optional approvals wait beside your copy', () => {
    expect(statusOfOnly(user(), shared(C, 'pending'))).toBe('running');
    expect(
      statusOfOnly(user({ notes: [{ level: 'review', code: 'unpinned_package', text: '' }] })),
    ).toBe('running');
  });

  it('should be not running when it starts in no project and nothing waits on you', () => {
    expect(statusOfOnly(user({ states: all('off') }))).toBe('idle');
    expect(statusOfOnly(shared(C, 'rejected'))).toBe('idle');
    expect(statusOfOnly(server({ scope: 'plugin', states: all('plugin_off') }))).toBe('idle');
  });
});

describe('groupCost', () => {
  it('should show the measured cost of a copy whose test worked', () => {
    const [group] = groupServers([user(), local(A, 'on', { test: tested({ loaded: 850 }) })]);
    expect(groupCost(group)).toEqual({ text: '~850 tokens', failed: false, tokens: 850 });
  });

  it('should say the test failed when no copy has a working test', () => {
    const [group] = groupServers([user({ test: tested({ status: 'failed' }) })]);
    expect(groupCost(group)).toEqual({ text: 'Test failed', failed: true, tokens: null });
  });

  it('should not show the cost of a copy that runs nowhere while another copy runs', () => {
    const [group] = groupServers([
      user(),
      shared(B, 'pending', { test: tested({ loaded: 1795 }) }),
    ]);
    expect(groupCost(group)).toEqual({ text: 'Not tested yet', failed: false, tokens: null });
  });

  it('should show a tested copy’s cost when no copy runs anywhere yet', () => {
    const [group] = groupServers([shared(A, 'pending', { test: tested({ loaded: 900 }) })]);
    expect(groupCost(group)).toEqual({ text: '~900 tokens', failed: false, tokens: 900 });
  });

  it('should say it is not tested yet when no copy was tested', () => {
    expect(groupCost(groupServers([user()])[0])).toEqual({
      text: 'Not tested yet',
      failed: false,
      tokens: null,
    });
  });
});

describe('copyLabel', () => {
  it('should say where each copy is set up in plain words', () => {
    expect(copyLabel(user(), NAMES)).toBe('Yours, for every project');
    expect(copyLabel(local(A, 'on'), NAMES)).toBe('Just for alpha, on this PC');
    expect(copyLabel(shared(B, 'pending'), NAMES)).toBe('Shared in beta’s .mcp.json');
    expect(copyLabel(server({ scope: 'plugin', plugin: 'desktop-commander' }), NAMES)).toBe(
      'From the desktop-commander plugin',
    );
  });
});

describe('serverColumns', () => {
  const columns = serverColumns();
  const col = (id: string) => columns.find((c) => c.id === id)!;
  const row = (...copies: Server[]) => serverRow(groupServers(copies)[0], NAMES);

  it('should have the server table’s columns, the name first and never hidden', () => {
    expect(columns.map((c) => c.header)).toEqual([
      'Server',
      'Runs in',
      'Needs you',
      'Context at start',
    ]);
    expect(col('name').hideable).toBe(false);
  });

  it('should sort Runs in by how many projects it starts in, most first', () => {
    const everywhere = row(user());
    const two = row(user({ states: all('off', [A, 'on'], [B, 'on']) }));
    expect(col('runs').firstDir).toBe('desc');
    expect([col('runs').value(everywhere), col('runs').value(two)]).toEqual([4, 2]);
    expect(cellText(col('runs'), two)).toBe('alpha and beta');
  });

  it('should sort Needs you by what is most urgent, with nothing to do last', () => {
    const waits = row(shared(C, 'pending'));
    const optional = row(user(), shared(C, 'pending'));
    const review = row(user({ notes: [{ level: 'review', code: 'unpinned_package', text: '' }] }));
    const nothing = row(user());
    expect([waits, optional, review, nothing].map((r) => col('needs').value(r))).toEqual([
      0,
      1,
      2,
      null,
    ]);
    expect(cellText(col('needs'), review)).toBe('1 setup note to read');
    expect(cellText(col('needs'), nothing)).toBe('');
  });

  it('should join every question and note in Needs you, so a filter or export reads them all', () => {
    const r = row(
      user({ states: all('on', [A, 'off']), test: tested({ status: 'failed' }) }),
      shared(A, 'pending'),
    );
    expect(cellText(col('needs'), r)).toBe('Approve or reject in alpha; 1 problem');
  });

  it('should sort Context at start by the measured tokens, most first, unmeasured last', () => {
    const measured = row(user({ test: tested({ loaded: 850 }) }));
    const untested = row(user());
    expect(col('cost').firstDir).toBe('desc');
    expect([col('cost').value(measured), col('cost').value(untested)]).toEqual([850, null]);
    expect(cellText(col('cost'), untested)).toBe('Not tested yet');
  });
});

describe('STATUS_GROUPERS', () => {
  const [status] = STATUS_GROUPERS;

  it('should head the rows Needs you, Running and Not running, in that order', () => {
    expect(status.key(serverRow(groupServers([shared(C, 'pending')])[0], NAMES))).toBe('needs');
    expect(status.order).toEqual(['needs', 'running', 'idle']);
    expect(status.order!.map((k) => status.title!(k))).toEqual([
      'Needs you',
      'Running',
      'Not running',
    ]);
    expect(status.text!('running')).toBe('Starts in at least one project.');
  });

  it('should colour a decision waiting orange, running green and not running grey', () => {
    expect(status.order!.map((k) => status.tone!(k))).toEqual(['orange', 'green', '']);
  });
});
