import { describe, expect, it } from 'vitest';
import { Server, ServerChange, ServerState, ServerTest } from '../../core/server-models';
import {
  batchSummary,
  nameParts,
  liveBatch,
  problems,
  projectCost,
  reachLine,
  reviewCount,
  rowAction,
  scopeLabel,
  sortServers,
  stateWords,
  testWords,
  tokenText,
  transportWords,
} from './server-words';

const A = 'C:\\code\\alpha';
const B = 'C:\\code\\beta';
const C = 'C:\\code\\gamma';
const NAMES = new Map([
  [A, 'alpha'],
  [B, 'beta'],
  [C, 'gamma'],
]);

function server(over: Partial<Server> = {}): Server {
  return {
    key: 'user:files',
    name: 'files',
    scope: 'user',
    plugin: null,
    project: null,
    source: 'C:\\Users\\me\\.claude.json',
    transport: 'stdio',
    command: 'npx',
    args: ['-y', 'files-mcp'],
    url: '',
    env_names: [],
    header_names: [],
    always_load: false,
    states: {},
    notes: [],
    changes: [],
    test: null,
    ...over,
  };
}

function tested(over: Partial<ServerTest> = {}): ServerTest {
  return {
    status: 'ok',
    latency_ms: 120,
    error: '',
    server_name: 'files',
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

function states(...s: ServerState[]): Record<string, ServerState> {
  return Object.fromEntries(s.map((v, i) => [[A, B, C][i], v]));
}

function change(over: Partial<ServerChange> = {}): ServerChange {
  return {
    id: 'c1',
    section: 'mcp.off',
    name: 'files',
    file: 'C:\\Users\\me\\.claude.json',
    project: A,
    before: false,
    after: true,
    source: 'skillcheck',
    texts: [],
    at: '2026-12-14T10:00:00Z',
    undone_at: null,
    keys: [],
    batch: null,
    ...over,
  };
}

describe('stateWords', () => {
  it('should say what each state means in plain words', () => {
    expect(stateWords.on).toBe('On');
    expect(stateWords.off).toBe('Off here');
    expect(stateWords.pending).toBe('Waiting for your approval');
    expect(stateWords.rejected).toBe('Rejected');
    expect(stateWords.shadowed).toBe('Another copy starts instead');
    expect(stateWords.plugin_off).toBe('Its plugin is off here');
  });
});

describe('reachLine', () => {
  it('should say on everywhere when every project where it counts has it on', () => {
    expect(reachLine(server({ states: states('on', 'on', 'shadowed') }), NAMES)).toBe(
      'on everywhere',
    );
  });

  it('should count on projects against those where this copy would start', () => {
    expect(reachLine(server({ states: states('on', 'off', 'shadowed') }), NAMES)).toBe(
      'on in 1 of 2',
    );
  });

  it('should name the shared state when it is on nowhere', () => {
    expect(reachLine(server({ states: states('plugin_off', 'plugin_off') }), NAMES)).toBe(
      'its plugin is off here',
    );
    expect(reachLine(server({ states: states('off', 'off') }), NAMES)).toBe('off everywhere');
  });

  it('should say off everywhere when it is on nowhere for mixed reasons', () => {
    expect(reachLine(server({ states: states('off', 'plugin_off') }), NAMES)).toBe(
      'off everywhere',
    );
  });

  it('should not call a fully shadowed server on everywhere', () => {
    expect(reachLine(server({ states: states('shadowed', 'shadowed') }), NAMES)).toBe(
      'another copy starts instead',
    );
  });

  it('should say when no project has it at all', () => {
    expect(reachLine(server({ states: {} }), NAMES)).toBe('not in any project yet');
  });

  it('should name the project for a project server', () => {
    const own = (s: ServerState) => server({ scope: 'project', project: A, states: { [A]: s } });
    expect(reachLine(own('on'), NAMES)).toBe('on in alpha');
    expect(reachLine(own('off'), NAMES)).toBe('off in alpha');
    expect(reachLine(own('pending'), NAMES)).toBe('waiting for your approval in alpha');
  });
});

describe('problems', () => {
  it('should list every problem note and every project waiting for approval, keyed by server', () => {
    const list = problems(
      [
        server({
          key: 'k1',
          notes: [
            { level: 'problem', code: 'secret_in_config', text: 'A token sits in the file' },
            { level: 'review', code: 'plain_http', text: 'Plain http' },
          ],
        }),
        server({ key: 'k2', name: 'db', states: states('pending', 'on', 'pending') }),
        server({ key: 'k3' }),
      ],
      NAMES,
    );
    expect(list.map((p) => [p.key, p.kind, p.project])).toEqual([
      ['k1', 'problem', null],
      ['k2', 'pending', A],
      ['k2', 'pending', C],
    ]);
    expect(list[0].text).toBe('A token sits in the file');
    expect(list[1].text).toBe('Waiting for your approval in alpha');
  });
});

describe('reviewCount', () => {
  it('should count review notes, not servers', () => {
    const review = { level: 'review' as const, code: 'plain_http', text: '' };
    expect(
      reviewCount([
        server({ notes: [review, { ...review, code: 'unpinned_package' }] }),
        server({ notes: [review] }),
        server({ notes: [{ level: 'problem', code: 'secret_in_config', text: '' }] }),
      ]),
    ).toBe(3);
  });
});

describe('sortServers', () => {
  it('should put problems first, then waiting approvals, then review notes, then by name', () => {
    const review = { level: 'review' as const, code: 'plain_http', text: '' };
    const sorted = sortServers([
      server({ key: 'plain-b', name: 'b' }),
      server({ key: 'review', name: 'a', notes: [review] }),
      server({ key: 'plain-a', name: 'a' }),
      server({ key: 'pending', name: 'z', states: states('pending') }),
      server({
        key: 'problem',
        name: 'zz',
        notes: [{ level: 'problem', code: 'secret_in_config', text: '' }],
      }),
    ]);
    expect(sorted.map((s) => s.key)).toEqual([
      'problem',
      'pending',
      'review',
      'plain-a',
      'plain-b',
    ]);
  });
});

describe('scopeLabel and transportWords', () => {
  it('should say where a server is defined in plain words', () => {
    expect(scopeLabel('user')).toBe('Every project');
    expect(scopeLabel('local')).toBe('One project, this PC');
    expect(scopeLabel('project')).toBe('One project, shared');
    expect(scopeLabel('plugin')).toBe('From a plugin');
  });

  it('should say what the transport does before its technical name', () => {
    expect(transportWords('stdio')).toBe('Runs a program on this PC (stdio)');
    expect(transportWords('http')).toBe('Talks to a web address (HTTP)');
    expect(transportWords('sse')).toBe('Talks to a web address (SSE)');
  });
});

describe('batchSummary', () => {
  it('should group rows of one batch and count the projects', () => {
    const groups = batchSummary(
      [
        change({ id: 'c1', batch: 'b1', project: A }),
        change({ id: 'c2', batch: 'b1', project: B }),
        change({ id: 'c3', batch: null, project: C, after: false, at: '2026-12-13T10:00:00Z' }),
      ],
      NAMES,
    );
    expect(groups.map((g) => [g.id, g.text, g.changeId])).toEqual([
      ['b1', 'Turned off in 2 projects', 'c1'],
      ['c3', 'Turned on in gamma', 'c3'],
    ]);
    expect(groups[0].rows.length).toBe(2);
  });

  it('should call an approval that also lifts a rejection an approval', () => {
    const [g] = batchSummary(
      [
        change({ id: 'r', batch: 'b', section: 'mcp.rejected', after: false, before: true }),
        change({ id: 'a', batch: 'b', section: 'mcp.approved', after: true }),
      ],
      NAMES,
    );
    expect(g.text).toBe('Approved in alpha');
  });

  it('should call a rejection that also lifts an approval a rejection', () => {
    const [g] = batchSummary(
      [
        change({ id: 'a', batch: 'b', section: 'mcp.approved', after: false, before: true }),
        change({ id: 'r', batch: 'b', section: 'mcp.rejected', after: true }),
      ],
      NAMES,
    );
    expect(g.text).toBe('Rejected in alpha');
  });

  it('should word a lifted approval or rejection on its own', () => {
    const approvedOff = change({ section: 'mcp.approved', after: false, before: true });
    const rejectedOff = change({ section: 'mcp.rejected', after: false, before: true });
    expect(batchSummary([approvedOff], NAMES)[0].text).toBe('Approval taken back in alpha');
    expect(batchSummary([rejectedOff], NAMES)[0].text).toBe('Rejection taken back in alpha');
  });

  it('should mark a batch undone and fall back to the folder name', () => {
    const [g] = batchSummary(
      [change({ project: 'C:\\code\\other', undone_at: '2026-12-14T11:00:00Z' })],
      NAMES,
    );
    expect(g.text).toBe('Turned off in other (undone)');
    expect(g.undone).toBe(true);
  });
});

describe('liveBatch', () => {
  it('should name the newest batch still in effect', () => {
    expect(
      liveBatch([
        change({ id: 'new', batch: 'b2', at: '2026-12-14T10:00:00Z', undone_at: 'x' }),
        change({ id: 'old', batch: 'b1', at: '2026-12-13T10:00:00Z' }),
      ]),
    ).toBe('b1');
    expect(liveBatch([change({ id: 'solo' })])).toBe('solo');
    expect(liveBatch([])).toBe('');
  });
});

describe('rowAction', () => {
  it('should offer the opposite switch for on and off, and approval only in the own project', () => {
    const own = server({ scope: 'project', project: A });
    expect(rowAction(own, A, 'on')).toBe('off');
    expect(rowAction(own, A, 'off')).toBe('on');
    expect(rowAction(own, A, 'pending')).toBe('approve');
    expect(rowAction(own, A, 'rejected')).toBe('approve');
    expect(rowAction(own, B, 'pending')).toBeNull();
    expect(rowAction(server(), A, 'rejected')).toBeNull();
  });

  it('should offer nothing where another copy or its plugin decides', () => {
    expect(rowAction(server(), A, 'shadowed')).toBeNull();
    expect(rowAction(server(), A, 'plugin_off')).toBeNull();
  });
});

describe('testWords', () => {
  it('should say how the last test went in plain words', () => {
    expect(testWords.ok).toBe('Works');
    expect(testWords.failed).toBe('Failed');
    expect(testWords.needs_sign_in).toBe('Needs you to sign in');
    expect(testWords.timed_out).toBe('No answer within 10 s');
  });
});

describe('tokenText', () => {
  it('should round token estimates and mark them as approximate', () => {
    expect(tokenText(0)).toBe('~0 tokens');
    expect(tokenText(850)).toBe('~850 tokens');
    expect(tokenText(1000)).toBe('~1k tokens');
    expect(tokenText(1234)).toBe('~1.2k tokens');
    expect(tokenText(12345)).toBe('~12k tokens');
  });
});

describe('projectCost', () => {
  it('should add up what servers on in the project load, and count the ones not measured', () => {
    const cost = projectCost(
      [
        server({ key: 'a', states: { [A]: 'on' }, test: tested({ loaded: 1000 }) }),
        server({ key: 'b', states: { [A]: 'on' }, test: tested({ loaded: 250 }) }),
        server({ key: 'c', states: { [A]: 'on' }, test: tested({ status: 'failed' }) }),
        server({ key: 'd', states: { [A]: 'on' } }),
        server({ key: 'e', states: { [A]: 'off' }, test: tested({ loaded: 9000 }) }),
        server({ key: 'f', states: { [B]: 'on' }, test: tested({ loaded: 9000 }) }),
      ],
      A,
    );
    expect(cost).toEqual({ tokens: 1250, measured: 2, unmeasured: 2 });
  });
});

describe('problems from connection tests', () => {
  it('should list a server whose last test did not work, but not one that works', () => {
    const list = problems(
      [
        server({ key: 'bad', test: tested({ status: 'needs_sign_in' }) }),
        server({ key: 'good', test: tested() }),
      ],
      NAMES,
    );
    expect(list.map((p) => [p.key, p.kind, p.text])).toEqual([
      ['bad', 'problem', 'Last connection test: Needs you to sign in'],
    ]);
  });

  it('should sort a server whose test failed with the problems', () => {
    const sorted = sortServers([
      server({ key: 'plain', name: 'a' }),
      server({ key: 'failed', name: 'z', test: tested({ status: 'timed_out' }) }),
    ]);
    expect(sorted.map((s) => s.key)).toEqual(['failed', 'plain']);
  });
});

describe('nameParts', () => {
  it('should offer a line break only after each colon, so no word is cut', () => {
    expect(nameParts('plugin:desktop-commander:desktop-commander')).toEqual([
      'plugin:',
      'desktop-commander:',
      'desktop-commander',
    ]);
    expect(nameParts('context7')).toEqual(['context7']);
  });
});
