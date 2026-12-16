import { SkillSummary } from '../../core/models';
import { PluginDetails, PluginInfo } from '../../core/plugin-models';
import {
  hookLine,
  hookTools,
  idle,
  matchesText,
  partsLine,
  pluginUsage,
  scopeLine,
  scopeTag,
  shows,
  sortPlugins,
  stateLine,
  webLink,
} from './plugin-words';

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

  it('should filter by state, hooks and text, and sort by use', () => {
    const none = { uses: 0, uses30: 0, last: '', flagged: 0 };
    const hooked = plugin('h@m', {}, { hooks: [{ event: 'Stop', matchers: [], count: 1 }] });
    const off = plugin(
      'o@m',
      { on: false },
      { commands: [{ name: 'summarize', description: '' }] },
    );
    expect(shows(hooked, 'hooks', none)).toBe(true);
    expect(shows(off, 'off', none)).toBe(true);
    expect(shows(off, 'on', none)).toBe(false);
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
