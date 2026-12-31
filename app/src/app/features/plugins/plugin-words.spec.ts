import { SkillSummary } from '../../core/models';
import { PluginDetails, PluginInfo } from '../../core/plugin-models';
import { ColumnFilter, choices, keptRows } from '../../shared/filters/filter-model';
import {
  hookLine,
  hookTools,
  idle,
  matchesText,
  partsLine,
  pluginColumns,
  pluginUsage,
  scopeLine,
  scopeTag,
  sortPlugins,
  stateLine,
  webLink,
} from './plugin-words';
import { improveState } from '../../shared/improve-state.testing';

const NOW = Date.parse('2026-12-14T12:00:00Z');

function details(over: Partial<PluginDetails> = {}): PluginDetails {
  return {
    display_name: 'Notes',
    description: 'Tidies notes',
    version: '1.0',
    author: '',
    homepage: '',
    repository: '',
    license: '',
    keywords: [],
    category: '',
    source: 'm',
    installed_at: '',
    updated_at: '',
    folder: '',
    skills: [],
    commands: [],
    agents: [],
    hooks: [],
    mod: false,
    servers: [],
    settings: [],
    context_tokens: 0,
    ...over,
  };
}

function plugin(
  id: string,
  over: Partial<PluginInfo> = {},
  d: Partial<PluginDetails> = {},
): PluginInfo {
  return {
    id,
    name: id.split('@')[0],
    marketplace: 'm',
    synced: false,
    project: '',
    project_name: '',
    scope: 'user',
    on: true,
    differs_in: [],
    skills: [],
    skill_names: [],
    warning: '',
    changes: [],
    details: details({ display_name: id.split('@')[0], ...d }),
    ...over,
  };
}

function summary(
  id: string,
  uses: number,
  uses30: number,
  last: string,
  verdict = '',
): SkillSummary {
  return {
    id,
    name: id,
    description: '',
    origin_type: 'claude-code',
    origin_ref: id,
    origin: {},
    stage: 'imported',
    created_at: '',
    updated_at: '',
    latest_version: null,
    latest_check: verdict ? ({ verdict } as unknown as SkillSummary['latest_check']) : null,
    latest_pipeline: null,
    improve: improveState(),
    usage: last
      ? {
          uses,
          uses_30d: uses30,
          uses_60d: uses,
          uses_90d: uses,
          by_claude: uses,
          by_command: 0,
          last_used: last,
          projects: [],
        }
      : null,
  };
}

describe('plugin words', () => {
  it('should say when a hook runs, with the tools it watches', () => {
    expect(hookLine({ event: 'PreToolUse' })).toBe('Before a tool runs');
    expect(hookLine({ event: 'Brand new' })).toBe('Brand new');
  });

  it('should name the tools a hook watches without its pattern syntax', () => {
    expect(hookTools(['Bash', 'Write|Edit'])).toBe('Bash, Write, Edit');
    expect(hookTools(['^(Bash|Read|mcp__plugin_x__.*|mcp__.*)$', 'Read'])).toBe(
      'Bash, Read and 2 more patterns',
    );
    expect(hookTools(['mcp__.*'])).toBe('1 pattern');
    expect(hookTools(['*'])).toBe('Every tool');
    expect(hookTools([''])).toBe('Every tool');
    expect(hookTools([])).toBe('');
  });

  it('should say where a plugin is on', () => {
    expect(stateLine(plugin('a@m'))).toBe('On everywhere');
    expect(stateLine(plugin('a@m', { on: false, differs_in: ['proj-a'] }))).toBe(
      'Off everywhere except proj-a',
    );
    expect(
      stateLine(plugin('a@m', { project: 'C:\\R\\Billing\\src', project_name: 'Billing\\src' })),
    ).toBe('On in Billing\\src, the only project it is installed for');
  });

  it('should say where a plugin is installed, short and in full', () => {
    const user = plugin('a@m');
    const shared = plugin('a@m', {
      scope: 'project',
      project: 'C:\\R\\proj-b',
      project_name: 'proj-b',
    });
    const local = plugin('a@m', {
      scope: 'local',
      project: 'C:\\R\\proj-b',
      project_name: 'proj-b',
    });
    const account = plugin('a@synced', { scope: 'account', synced: true });
    expect([user, shared, local, account].map(scopeTag)).toEqual([
      'Every project',
      'proj-b · shared',
      'proj-b · this computer',
      'Claude account',
    ]);
    expect(scopeLine(user)).toBe('Every project on this computer (user scope)');
    expect(scopeLine(shared)).toBe(
      'Only proj-b, through its shared settings, so everyone who uses that repo gets it (project scope)',
    );
    expect(scopeLine(local)).toBe('Only proj-b, and only on this computer (local scope)');
    expect(scopeLine(account)).toBe('Every project, synced from your Claude.ai account');
  });

  it('should add up runs and flagged checks across its skills', () => {
    const p = plugin('a@m', {
      skills: [
        { id: 's1', name: 's1' },
        { id: 's2', name: 's2' },
        { id: 'gone', name: 'g' },
      ],
    });
    const byId = new Map([
      ['s1', summary('s1', 5, 2, '2026-12-01T00:00:00Z', 'REVIEW')],
      ['s2', summary('s2', 1, 0, '2026-08-01T00:00:00Z', 'PASS')],
    ]);
    const u = pluginUsage(p, byId);
    expect(u).toEqual({ uses: 6, uses30: 2, last: '2026-12-01T00:00:00Z', flagged: 1 });
    expect(idle(plugin('a@m', {}, { skills: [{ name: 's1', description: '' }] }), u, NOW)).toBe(
      false,
    );
    const old = pluginUsage(plugin('b@m', { skills: [{ id: 's2', name: 's2' }] }), byId);
    expect(idle(plugin('b@m', {}, { skills: [{ name: 's2', description: '' }] }), old, NOW)).toBe(
      true,
    );
    expect(idle(plugin('c@m'), old, NOW)).toBe(false);
  });

  it('should filter by its switch, hooks, use and what it adds', () => {
    const none = { uses: 0, uses30: 0, last: '', flagged: 0 };
    const skills = [{ name: 's', description: '' }];
    const hooked = plugin('h@m', {}, { hooks: [{ event: 'Stop', matchers: [], count: 1 }] });
    const mod = plugin('m@m', { on: false }, { mod: true });
    const some = plugin('s@m', { differs_in: ['alpha'] }, { skills, context_tokens: 900 });
    const quiet = plugin('q@m', { on: false }, { skills });
    const all = [hooked, mod, some, quiet];
    const ran = { ...none, uses: 9, uses30: 3, last: '2026-12-10T00:00:00Z' };
    const old = { ...none, uses: 1, last: '2026-10-20T00:00:00Z' };
    const columns = pluginColumns((p) => (p === some ? ran : p === quiet ? old : none), NOW);
    const kept = (id: string, f: ColumnFilter) =>
      keptRows(columns, { [id]: f }, all, '', NOW).map((p) => p.id);
    const only = (...picked: string[]): ColumnFilter => ({ kind: 'choice', picked });
    expect(kept('on', only('On'))).toEqual(['h@m']);
    expect(kept('on', only('On', 'On, except in some projects'))).toEqual(['h@m', 's@m']);
    expect(kept('on', only('Off'))).toEqual(['m@m', 'q@m']);
    expect(kept('hooks', only('Yes')), 'an interface mod runs code too').toEqual(['h@m', 'm@m']);
    expect(kept('runs', { kind: 'number', min: 1, max: null })).toEqual(['s@m']);
    expect(kept('tokens', { kind: 'number', min: 500, max: null })).toEqual(['s@m']);
    const when = columns.find((c) => c.id === 'ran')!;
    expect(choices(when, {}, all, all).map((c) => [c.value, c.count])).toEqual([
      ['Last 30 days', 1],
      ['30 to 90 days ago', 1],
      ['Has no skills', 2],
    ]);
  });

  it('should search by text and sort by use', () => {
    const none = { uses: 0, uses30: 0, last: '', flagged: 0 };
    const hooked = plugin('h@m', {}, { hooks: [{ event: 'Stop', matchers: [], count: 1 }] });
    const off = plugin(
      'o@m',
      { on: false },
      { commands: [{ name: 'summarize', description: '' }] },
    );
    expect(matchesText(off, 'SUMMAR')).toBe(true);
    expect(matchesText(off, 'zzz')).toBe(false);
    const busy = { ...none, uses: 9, uses30: 3 };
    const usage = (p: PluginInfo) => (p === off ? busy : none);
    expect(sortPlugins([hooked, off], 'used', usage).map((p) => p.id)).toEqual(['o@m', 'h@m']);
    expect(sortPlugins([off, hooked], 'name', usage).map((p) => p.id)).toEqual(['h@m', 'o@m']);
  });

  it('should list what a plugin adds and link only web addresses', () => {
    const p = plugin(
      'a@m',
      {},
      {
        skills: [
          { name: 'x', description: '' },
          { name: 'y', description: '' },
        ],
        hooks: [{ event: 'Stop', matchers: [], count: 1 }],
        servers: [{ name: 'db', runs: 'npx db' }],
      },
    );
    expect(partsLine(p)).toBe('2 skills · 1 hook · 1 MCP server');
    expect(webLink('https://example.com')).toBe('https://example.com');
    expect(webLink('javascript:alert(1)')).toBe('');
  });
});
