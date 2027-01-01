import { describe, expect, it } from 'vitest';
import { SkillSummary, Stage } from '../../core/models';
import { PluginInfo } from '../../core/plugin-models';
import { Server, ServersList } from '../../core/server-models';
import { hook, hookList } from '../hooks/hook-words.spec';
import { memory } from '../memory/memory-words.spec';
import { permissionList, rule, summary } from '../permissions/permission-words.spec';
import { KIND_WORDS } from '../parts/part-words';
import { part } from '../parts/part-words.spec';
import { project } from '../projects/project-words.spec';
import { skill } from '../skills/skill-words.spec';
import {
  boardCard,
  hooksCard,
  memoryCard,
  partsCard,
  permissionsCard,
  pluginsCard,
  projectsCard,
  serversCard,
  skillsCard,
  setupCard,
} from './overview-words';
import { SetupItem, SetupView } from '../../core/setup-models';
import { improveState } from '../../shared/improve-state.testing';

export function row(id: string, stage: Stage): SkillSummary {
  return {
    id,
    name: id,
    description: '',
    origin_type: 'claude-code',
    origin_ref: id,
    origin: {},
    stage,
    created_at: '',
    updated_at: '',
    latest_version: null,
    latest_check: null,
    latest_pipeline: null,
    improve: improveState(),
    usage: null,
  };
}

export function plugin(id: string, over: Partial<PluginInfo> = {}): PluginInfo {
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
    details: {
      display_name: id,
      description: '',
      version: '',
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
    },
    ...over,
  };
}

export function server(name: string, over: Partial<Server> = {}): Server {
  return {
    key: `user:${name}`,
    name,
    scope: 'user',
    plugin: null,
    project: null,
    source: 'C:\\Users\\u\\.claude.json',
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

export function servers(list: Server[]): ServersList {
  return { servers: list, projects: [], everywhere: '', summaries: false };
}

const texts = (lines: readonly { text: string; look: boolean }[]) =>
  lines.map((l) => (l.look ? `! ${l.text}` : l.text));

describe('skillsCard', () => {
  it('should flag skills missing from the board and count what loads in every session', () => {
    const card = skillsCard({
      skills: [
        skill('a', { tokens: 1200 }),
        skill('b', { board_id: null, tokens: 300 }),
        skill('c', { switch: { state: 'off', off_in: [], on_in: [], user_in: [] }, tokens: 5000 }),
        skill('p', { applies: 'project', project: 'C:\\p', tokens: 9000 }),
      ],
      folder: '',
      projects: 1,
      listing: null,
    });
    expect(card.count).toBe(4);
    expect(card.unit).toBe('skills Claude Code loads');
    // c is off and p only loads in its project, so neither costs every session.
    expect(texts(card.lines)).toEqual([
      '! 1 isn’t on the Workflow board yet',
      '1 is switched off somewhere',
      'Names and descriptions add up to ~1.5k tokens',
    ]);
  });

  it('should warn when the newest chat showed Claude skills by name only, and say how many are from connectors', () => {
    const listing = {
      seen_at: '',
      project_name: 'p',
      tokens: 7580,
      skills: 287,
      full: 41,
      cut: 0,
      name_only: 246,
      connector: 102,
    };
    const lines = (l: typeof listing) =>
      texts(
        skillsCard({ skills: [skill('a', { tokens: 10 })], folder: '', projects: 1, listing: l })
          .lines,
      );
    expect(lines(listing)).toEqual([
      '! Claude’s skill list is full: 246 of 287 skills reached it by name only',
      '102 of the 287 come from claude.ai connectors',
      'Names and descriptions add up to ~10 tokens',
    ]);
    expect(lines({ ...listing, name_only: 0, full: 287 })).toEqual([
      'Names and descriptions add up to ~10 tokens',
    ]);
    expect(lines({ ...listing, connector: 0 })).toHaveLength(2);
    // Before it drops descriptions, Claude Code shortens them: a milder sign that the list is nearly full.
    expect(
      lines({ ...listing, skills: 152, full: 57, cut: 95, name_only: 0, connector: 0 }),
    ).toEqual([
      '! Claude’s skill list is nearly full: 95 of 152 skills reached it with a shortened description',
      'Names and descriptions add up to ~10 tokens',
    ]);
  });
});

describe('boardCard', () => {
  it('should put review and blocked first and leave out stages with nothing in them', () => {
    const card = boardCard([
      row('a', 'needs_review'),
      row('b', 'needs_review'),
      row('c', 'checking'),
      row('d', 'approved'),
    ]);
    expect(card.count).toBe(4);
    expect(texts(card.lines)).toEqual(['! 2 need your review', '1 is being checked or improved']);
  });

  it('should say "skill" for one', () => {
    expect(boardCard([row('a', 'imported')]).unit).toBe('skill on the Workflow board');
  });
});

describe('pluginsCard', () => {
  it('should count on and off and the ones switched the other way somewhere', () => {
    const card = pluginsCard([
      plugin('a@m'),
      plugin('b@m', { on: false }),
      plugin('c@m', { differs_in: ['C:\\p'] }),
    ]);
    expect(texts(card.lines)).toEqual([
      '2 on, 1 off',
      '1 is switched the other way in some projects',
    ]);
  });
});

describe('serversCard', () => {
  it('should count a server with several problems once and add up review notes', () => {
    const card = serversCard(
      servers([
        server('a', {
          notes: [
            { level: 'problem', code: 'x', text: 'Missing command' },
            { level: 'review', code: 'y', text: 'Runs a shell' },
          ],
          test: {
            status: 'failed',
            latency_ms: 0,
            error: '',
            server_name: '',
            server_version: '',
            protocol_version: '',
            tools: [],
            at_start: 0,
            all_tools: 0,
            loaded: 0,
            at: '',
          },
        }),
        server('b', { notes: [{ level: 'review', code: 'y', text: 'Runs a shell' }] }),
        server('c'),
      ]),
    );
    expect(card.count).toBe(3);
    expect(texts(card.lines)).toEqual(['! 1 has a problem', '! 2 setup notes to read']);
  });

  it('should have no lines when nothing is wrong', () => {
    expect(serversCard(servers([server('a')])).lines).toEqual([]);
  });
});

describe('projectsCard', () => {
  it('should count recent projects and the ones set up differently', () => {
    const now = Date.parse('2026-12-16T12:00:00Z');
    const card = projectsCard(
      {
        projects: [
          project('a', { last_used: '2026-12-10T08:00:00+00:00', skills_off: ['tdd'] }),
          project('b', { last_used: '2026-01-01T08:00:00+00:00' }),
          project('c', { last_used: null }),
        ],
        user_memory: [],
      },
      now,
    );
    expect(card.count).toBe(3);
    expect(texts(card.lines)).toEqual([
      '1 used in the last 30 days',
      '1 is set up differently from everywhere else',
    ]);
  });
});

describe('partsCard', () => {
  it('should count what loads, flag problems, and note what is replaced or set aside', () => {
    const card = partsCard(
      {
        items: [
          part('a'),
          part('b', { replaced_by: 'project', replaced_in: ['x'] }),
          part('', { problems: ['It has no name'] }),
        ],
        aside: [{ id: 'fc_1', name: 'c', file: 'c.md', at: '' }],
        folder: '',
      },
      KIND_WORDS.agents,
    );
    expect(card.count).toBe(2);
    expect(card.unit).toBe('agents');
    expect(texts(card.lines)).toEqual([
      '! 1 has a problem',
      '1 is replaced by another with its name',
      '1 set aside',
    ]);
  });
});

describe('hooksCard', () => {
  const problem = { level: 'problem' as const, code: 'missing_script', text: 'x' };
  const review = { level: 'review' as const, code: 'every_tool', text: 'y' };

  it('should count hooks, ask a look at problems and only mention notes worth a look', () => {
    const card = hooksCard(
      hookList({ hooks: [hook(), hook({ notes: [problem, review] }), hook({ notes: [review] })] }),
    );
    expect(card.count).toBe(3);
    expect(card.unit).toBe('hooks');
    expect(card.lines).toEqual([
      { text: '1 has a problem', look: true },
      { text: '1 is worth a look', look: false },
    ]);
  });

  it('should say when a setting switches every hook off', () => {
    const off = hookList({
      hooks: [hook()],
      disabled_by: [{ file: 'f', scope: 'user', project_name: '' }],
    });
    expect(hooksCard(off).lines[0]).toEqual({
      text: 'None run: a setting switches every hook off',
      look: true,
    });
    const oneProject = hookList({
      disabled_by: [{ file: 'f', scope: 'local', project_name: 'api' }],
    });
    expect(hooksCard(oneProject).lines).toEqual([]);
  });
});

describe('memoryCard', () => {
  it('should count memory files, ask a look at problems and mention what a setting leaves out', () => {
    const card = memoryCard({
      items: [memory(), memory({ problems: ['x'] }), memory({ off: 'excluded' })],
      aside: [],
      folder: '',
    });
    expect(card.count).toBe(3);
    expect(card.unit).toBe('memory files');
    expect(card.lines).toEqual([
      { text: '1 has a problem', look: true },
      { text: '1 is left out by a setting', look: false },
    ]);
  });
});

describe('permissionsCard', () => {
  it('should count every rule, ask a look at rules that do nothing and mention the rest', () => {
    const note = (level: 'problem' | 'review') => ({ level, code: 'x', text: 'x' });
    const card = permissionsCard(
      permissionList({
        files: [
          summary({
            counts: { allow: 1000, ask: 1, deny: 10 },
            flagged: [
              { ...rule(), list: 'allow', notes: [note('problem')] },
              { ...rule(), list: 'allow', notes: [note('review')] },
            ],
          }),
          summary({
            scope: 'local',
            counts: { allow: 0, ask: 0, deny: 3 },
            mode_notes: [note('review')],
          }),
        ],
      }),
    );
    expect(card.count).toBe(1014);
    expect(card.unit).toBe('permission rules');
    expect(card.lines).toEqual([
      { text: '1 rule does nothing', look: true },
      { text: '2 worth a look', look: false },
      { text: 'In 2 settings files', look: false },
    ]);
  });
});

export function setupItem(over: Partial<SetupItem> = {}): SetupItem {
  return {
    id: 'start',
    group: 'start',
    title: 'What every session loads before you type',
    state: 'good',
    value: '30K tokens',
    why: '',
    todo: '',
    basis: 'measured',
    link: '',
    fix: null,
    rows: [],
    ...over,
  };
}

export function setupView(): SetupView {
  return {
    groups: [
      { id: 'start', title: 'Before you type' },
      { id: 'hooks', title: 'Hooks' },
    ],
    items: [
      setupItem(),
      setupItem({
        id: 'slow_hooks',
        group: 'hooks',
        title: 'Hooks that slow every step',
        state: 'bad',
        value: '2 slow hook(s), 40 s in all',
      }),
    ],
    switched_off: [],
  };
}

describe('setupCard', () => {
  it('should count the checks that want a look and name the worst', () => {
    const c = setupCard(setupView());
    expect(c.count).toBe(1);
    expect(c.lines).toEqual([
      { text: 'Hooks that slow every step: 2 slow hook(s), 40 s in all', look: true },
    ]);
  });

  it('should say all is fine when nothing wants a look', () => {
    const v = setupView();
    const c = setupCard({ ...v, items: [v.items[0]] });
    expect(c.lines).toEqual([{ text: 'All 1 check looks fine', look: false }]);
  });
});
