import { SkillSummary, SkillUsage, SwitchInfo } from '../../core/models';
import {
  fromOptions,
  matches,
  sharedNames,
  stateOptions,
  usedOptions,
  whereOptions,
} from './board-filter';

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
const none = { text: '', where: '', from: '', used: '', state: '' };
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

describe('board filter', () => {
  it('should keep every skill when nothing is chosen', () => {
    expect(all.filter((s) => matches(s, none))).toEqual(all);
  });

  it('should keep only the skills that apply where chosen', () => {
    expect(all.filter((s) => matches(s, { ...none, where: 'global' }))).toEqual([own, plug]);
    expect(all.filter((s) => matches(s, { ...none, where: 'project:C:\\Repos\\RotasAI' }))).toEqual(
      [proj],
    );
    expect(all.filter((s) => matches(s, { ...none, where: 'none' }))).toEqual([gh]);
  });

  it('should keep only the skills that came from the chosen place, combined with the other filters', () => {
    expect(all.filter((s) => matches(s, { ...none, from: 'plugin' }))).toEqual([plug]);
    expect(all.filter((s) => matches(s, { ...none, where: 'global', from: 'own' }))).toEqual([own]);
  });

  it('should match typed text against the labels too', () => {
    expect(all.filter((s) => matches(s, { ...none, text: 'rotasai' }))).toEqual([proj]);
    expect(all.filter((s) => matches(s, { ...none, text: 'plugin: deep' }))).toEqual([plug]);
  });

  it('should offer only the choices some skill has, Global first and the rest last', () => {
    expect(whereOptions(all).map((o) => [o.value, o.label, o.count])).toEqual([
      ['global', 'Global', 2],
      ['project:C:\\Repos\\RotasAI', 'RotasAI', 1],
      ['none', 'Not loaded by Claude Code', 1],
    ]);
    expect(fromOptions(all).map((o) => o.value)).toEqual(['own', 'plugin', 'project', 'github']);
  });

  it('should list global copies set aside after the projects and before skills never loaded', () => {
    expect(whereOptions([...all, aside]).map((o) => [o.value, o.label])).toEqual([
      ['global', 'Global'],
      ['project:C:\\Repos\\RotasAI', 'RotasAI'],
      ['aside', 'Set aside'],
      ['none', 'Not loaded by Claude Code'],
    ]);
  });

  it('should keep skills by how recently they ran, counting never-run skills as unused', () => {
    const pick = (u: string) => byUse.filter((s) => matches(s, { ...none, used: u }, NOW));
    expect(pick('recent')).toEqual([recent]);
    expect(pick('idle30')).toEqual([quiet, old, never]);
    expect(pick('idle90')).toEqual([old, never]);
    expect(pick('never')).toEqual([never]);
  });

  it('should count each usage choice', () => {
    expect(usedOptions(byUse, NOW).map((o) => [o.value, o.count])).toEqual([
      ['recent', 1],
      ['idle30', 3],
      ['idle90', 2],
      ['never', 1],
    ]);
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
    const board = [tidy, twin, some, user, plug];
    const shared = sharedNames(board);
    const pick = (state: string) =>
      board.filter((s) => matches(s, { ...none, state }, NOW, shared));
    expect(pick('switchable')).toEqual([tidy, twin, some, user]);
    expect(pick('off')).toEqual([tidy, twin]);
    expect(pick('user')).toEqual([user]);
    expect(pick('some')).toEqual([some]);
    expect(pick('multi')).toEqual([tidy, twin]);
    expect(stateOptions(board).map((o) => [o.value, o.count])).toEqual([
      ['switchable', 4],
      ['off', 2],
      ['user', 1],
      ['some', 1],
      ['multi', 2],
    ]);
  });
});
