import { SkillSummary, SkillUsage, SwitchInfo } from '../../core/models';
import { ColumnFilter, Filters, When, choices, keptRows } from '../../shared/filters/filter-model';
import { boardColumns, matchesText } from './board-filter';
import { improveState } from '../../shared/improve-state.testing';

function skill(
  name: string,
  origin: Record<string, unknown>,
  usage: SkillUsage | null = null,
  switchInfo: SwitchInfo | null = null,
): SkillSummary {
  return {
    id: name,
    name,
    description: '',
    origin_type: 'claude-code',
    origin_ref: name,
    origin,
    stage: 'imported',
    created_at: '',
    updated_at: '',
    latest_version: null,
    latest_check: null,
    latest_pipeline: null,
    improve: improveState(),
    usage,
    switch: switchInfo,
  };
}

const own = skill('tidy', { applies: 'global', via: 'own' });
const plug = skill('deep-plan', { applies: 'global', via: 'plugin', plugin: 'deep-plan@pl' });
const proj = skill('rota', { applies: 'project', project: 'C:\\Repos\\RotasAI', via: 'project' });
const gh = skill('pdf', { type: 'github', owner: 'anthropics', repo: 'skills' });
const aside = skill('old', { applies: 'aside', via: 'own' });
const all = [own, plug, proj, gh];
const NOW = Date.parse('2026-12-14T12:00:00Z');

function used(last: string, uses30: number, uses90: number): SkillUsage {
  return {
    uses: uses90 + 1,
    uses_30d: uses30,
    uses_60d: uses90,
    uses_90d: uses90,
    by_claude: 1,
    by_command: 0,
    last_used: last,
    projects: [],
  };
}
const recent = skill(
  'recent',
  { applies: 'global', via: 'own' },
  used('2026-12-10T00:00:00Z', 2, 3),
);
const quiet = skill('quiet', { applies: 'global', via: 'own' }, used('2026-10-20T00:00:00Z', 0, 1));
const old = skill('old', { applies: 'global', via: 'own' }, used('2026-06-01T00:00:00Z', 0, 0));
const never = skill('never', { applies: 'global', via: 'own' });
const byUse = [recent, quiet, old, never];

const only = (...picked: string[]): ColumnFilter => ({ kind: 'choice', picked });
const ago = (when: When): ColumnFilter => ({ kind: 'date', when });
const kept = (skills: readonly SkillSummary[], filters: Filters) =>
  keptRows(boardColumns(skills, true), filters, skills, '', NOW);
const offered = (skills: readonly SkillSummary[], id: string) => {
  const column = boardColumns(skills, true).find((c) => c.id === id)!;
  return choices(column, {}, skills, skills).map((c) => [c.value, c.count]);
};

describe('board filter', () => {
  it('should keep every skill when nothing is chosen', () => {
    expect(kept(all, {})).toEqual(all);
    expect(all.filter((s) => matchesText(s, ' '))).toEqual(all);
  });

  it('should keep only the skills that apply where chosen', () => {
    expect(kept(all, { where: only('Global') })).toEqual([own, plug]);
    expect(kept(all, { where: only('RotasAI', 'Not loaded by Claude Code') })).toEqual([proj, gh]);
  });

  it('should tell apart two projects whose folders have the same name', () => {
    const at = (project: string) => skill(project, { applies: 'project', project, via: 'project' });
    const apps = [at('C:\\one\\src\\app'), at('C:\\two\\src\\app'), at('C:\\two\\site')];
    expect(offered(apps, 'where').map(([value]) => value)).toEqual([
      'C:\\one\\src\\app',
      'C:\\two\\src\\app',
      'site',
    ]);
    expect(kept(apps, { where: only('C:\\one\\src\\app') })).toEqual([apps[0]]);
  });

  it('should keep only the skills that came from the chosen place, combined with the other filters', () => {
    expect(kept(all, { from: only('Plugins') })).toEqual([plug]);
    expect(kept(all, { where: only('Global'), from: only('Your skills folder') })).toEqual([own]);
  });

  it('should match typed text against the labels too', () => {
    expect(all.filter((s) => matchesText(s, 'rotasai'))).toEqual([proj]);
    expect(all.filter((s) => matchesText(s, 'Plugin: deep'))).toEqual([plug]);
  });

  it('should offer only the choices some skill has, Global first and the rest last', () => {
    expect(offered([gh, aside, proj, plug, own], 'where')).toEqual([
      ['Global', 2],
      ['RotasAI', 1],
      ['Set aside', 1],
      ['Not loaded by Claude Code', 1],
    ]);
    expect(offered(all, 'from').map(([value]) => value)).toEqual([
      'Your skills folder',
      'Plugins',
      'Project folders',
      'GitHub imports',
    ]);
  });

  it('should keep skills by how recently they ran, counting never-run skills as unused', () => {
    expect(kept(byUse, { last: ago('30') })).toEqual([recent]);
    expect(kept(byUse, { last: ago('not30') })).toEqual([quiet, old, never]);
    expect(kept(byUse, { last: ago('not90') })).toEqual([old, never]);
    expect(kept(byUse, { last: ago('never') })).toEqual([never]);
    expect(kept(byUse, { runs: { kind: 'number', min: 1, max: null } })).toEqual([recent]);
  });

  it('should leave the usage filters out until the logs have been read', () => {
    const ids = boardColumns([], false).map((c) => c.id);
    expect(ids).toEqual(['where', 'from', 'switch', 'copies', 'check']);
  });

  it('should keep skills by their switch, and names that more than one skill has', () => {
    const on: SwitchInfo = { state: 'on', off_in: [], on_in: [], user_in: [] };
    const tidy = skill('tidy', { applies: 'global', via: 'own' }, null, { ...on, state: 'off' });
    const twin = skill('tidy', { applies: 'project', project: 'C:\\R\\a', via: 'project' }, null, {
      ...on,
      state: 'off',
      off_in: ['a'],
    });
    const some = skill('some', { applies: 'global', via: 'own' }, null, { ...on, state: 'some' });
    const user = skill('mine', { applies: 'global', via: 'own' }, null, { ...on, state: 'user' });
    const board = [plug, tidy, twin, some, user];
    expect(offered(board, 'switch')).toEqual([
      ['Off or user-only in some projects', 1],
      ['User-only', 1],
      ['Switched off', 2],
      ['Can’t be switched', 1],
    ]);
    expect(kept(board, { switch: only('Switched off') })).toEqual([tidy, twin]);
    expect(kept(board, { switch: only('User-only', 'Switched off') })).toEqual([tidy, twin, user]);
    expect(kept(board, { copies: only('In more than one place') })).toEqual([tidy, twin]);
  });
});
