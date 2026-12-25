import { SkillUsage } from '../../core/models';
import { InventorySkill } from '../../core/skill-inventory-models';
import { displayed } from '../../shared/data-grid/grid-model';
import { arranged } from '../../shared/data-grid/grid-table.spec';
import {
  SKILL_GROUPERS,
  SKILL_SORT,
  barShare,
  lastAge,
  listedText,
  listingLine,
  onState,
  inNameOrder,
  isOff,
  loadsEverywhere,
  matchesSearch,
  offSomewhere,
  onLine,
  placeOf,
  runsText,
  skillColumns,
  sourceLine,
  checkText,
  switchedText,
  userOnlySomewhere,
} from './skill-words';
import { skill } from './skill.rig';

export { skill };

const project = (name: string, projectName: string, state: 'on' | 'off' = 'on') =>
  skill(name, {
    applies: 'project',
    via: 'project',
    project: `C:\\R\\${projectName}`,
    project_name: projectName,
    switch: { state, off_in: state === 'off' ? [projectName] : [], on_in: [], user_in: [] },
  });
const plugin = (name: string, on: boolean, differs: string[] = []) =>
  skill(name, {
    via: 'plugin',
    plugin: 'design@m',
    switch: null,
    plugin_on: on,
    plugin_differs: differs,
  });

describe('skill words', () => {
  it('should sort each skill into where it comes from', () => {
    expect(
      [
        skill('a'),
        project('b', 'web'),
        plugin('c', true),
        skill('d', { via: 'claude_ai', switch: null }),
      ].map(placeOf),
    ).toEqual(['yours', 'project', 'plugin', 'claude_ai']);
  });

  it('should name where a skill came from in the board’s words', () => {
    expect(sourceLine(skill('a', { via: 'pack', repo: 'owner/pack' }))).toBe(
      'Skill pack: owner/pack',
    );
    expect(sourceLine(plugin('c', true))).toBe('Plugin: design');
  });

  it('should say where a personal skill is on, naming up to two projects', () => {
    expect(onLine(skill('a'), 9)).toBe('On everywhere');
    const some = (off: string[]) =>
      skill('a', { switch: { state: 'some', off_in: off, on_in: [], user_in: [] } });
    expect(onLine(some(['web']), 9)).toBe('Off in web');
    expect(onLine(some(['web', 'api']), 9)).toBe('Off in web and api');
    expect(onLine(some(['web', 'api', 'docs']), 9)).toBe('Off in 3 of 9 projects');
    const off = (on: string[]) =>
      skill('a', { switch: { state: 'off', off_in: [], on_in: on, user_in: [] } });
    expect(onLine(off([]), 9)).toBe('Off everywhere');
    expect(onLine(off(['web']), 9)).toBe('Off, except in web');
  });

  it('should say a project skill is on or off in its own project', () => {
    expect(onLine(project('b', 'Billing\\src'), 9)).toBe('On in Billing\\src');
    expect(onLine(project('b', 'web', 'off'), 9)).toBe('Off in web');
  });

  it('should say a plugin skill follows its plugin', () => {
    expect(onLine(plugin('c', true), 9)).toBe('On with its plugin');
    expect(onLine(plugin('c', true, ['web']), 9)).toBe('On, except in web (plugin off there)');
    expect(onLine(plugin('c', false), 9)).toBe('Off: its plugin is off');
    expect(onLine(plugin('c', false, ['web']), 9)).toBe('Plugin off, except in web');
  });

  it('should tell off everywhere from off somewhere', () => {
    const offAll = skill('a', { switch: { state: 'off', off_in: [], on_in: [], user_in: [] } });
    const some = skill('a', { switch: { state: 'some', off_in: ['web'], on_in: [], user_in: [] } });
    expect([isOff(offAll), offSomewhere(offAll)]).toEqual([true, true]);
    expect([isOff(some), offSomewhere(some)]).toEqual([false, true]);
    expect([isOff(skill('a')), offSomewhere(skill('a'))]).toEqual([false, false]);
    expect([isOff(plugin('c', false)), offSomewhere(plugin('c', true, ['web']))]).toEqual([
      true,
      true,
    ]);
  });

  it('should count runs for every skill, on the board or not', () => {
    expect(runsText(skill('a', { board_id: null }))).toBe('0');
    expect(runsText(skill('a', { board_id: null, usage: ran(3) }))).toBe('3');
  });

  it('should count runs over 30, 60 and 90 days, and say when it last ran', () => {
    const now = Date.parse('2026-12-16T12:00:00Z');
    const cols = Object.fromEntries(skillColumns(0, now).map((c) => [c.id, c]));
    const used: SkillUsage = {
      ...ran(9),
      uses_30d: 1,
      uses_60d: 4,
      uses_90d: 7,
      last_used: '2026-12-13T12:00:00Z',
    };
    const s = skill('a', { board_id: null, usage: used });
    expect(['runs30', 'runs60', 'runs90', 'runsAll'].map((id) => cols[id].value(s))).toEqual([
      1, 4, 7, 9,
    ]);
    expect(cols['runsAll'].header).toBe('All-time runs');
    expect(cols['last'].text!(s)).toBe('3 days ago');
    expect(cols['last'].value(s)).toBe(Date.parse('2026-12-13T12:00:00Z'));
    expect(cols['last'].text!(skill('b')), 'no run in the logs').toBe('Never');
    expect(cols['last'].value(skill('b')), 'so it sorts last either way').toBeNull();
  });

  it('should count what loads in every session: not project skills, not skills that are off', () => {
    expect(loadsEverywhere(skill('a'))).toBe(true);
    expect(loadsEverywhere(project('b', 'web'))).toBe(false);
    expect(loadsEverywhere(plugin('c', false))).toBe(false);
  });

  it('should search names, descriptions, projects and plugins', () => {
    expect(matchesSearch(skill('tidy'), 'TID')).toBe(true);
    expect(matchesSearch(skill('tidy'), 'what tidy')).toBe(true);
    expect(matchesSearch(project('b', 'Billing'), 'billing')).toBe(true);
    expect(matchesSearch(plugin('c', true), 'design')).toBe(true);
    expect(matchesSearch(skill('tidy'), 'nope')).toBe(false);
  });

  it('should size a run bar so one busy skill doesn’t flatten the rest', () => {
    expect(barShare(0, 290)).toBe(0);
    expect(barShare(290, 290)).toBe(1);
    expect(barShare(9, 290), 'a 9 still shows, at about 40%').toBeCloseTo(0.405, 2);
    expect(barShare(3, 0), 'nothing to compare with').toBe(0);
  });

  it('should say how recently a skill ran: this week, this month, earlier, or never', () => {
    const now = Date.parse('2026-12-16T12:00:00Z');
    const at = (iso: string) => skill('a', { usage: { ...ran(1), last_used: iso } });
    expect(lastAge(at('2026-12-10T12:00:00Z'), now)).toBe('week');
    expect(lastAge(at('2026-11-20T12:00:00Z'), now)).toBe('month');
    expect(lastAge(at('2026-10-01T12:00:00Z'), now)).toBe('older');
    expect(lastAge(skill('b'), now)).toBe('never');
  });

  it('should say whether a skill is on, off somewhere, or off', () => {
    expect(onState(skill('a'))).toBe('on');
    expect(
      onState(skill('a', { switch: { state: 'some', off_in: ['web'], on_in: [], user_in: [] } })),
    ).toBe('some');
    expect(
      onState(skill('a', { switch: { state: 'off', off_in: [], on_in: [], user_in: [] } })),
    ).toBe('off');
    expect(onState(plugin('c', false))).toBe('off');
  });

  it('should group plugin skills by their plugin, named without its marketplace', () => {
    const from = (name: string, id: string) =>
      skill(name, { via: 'plugin', plugin: id, switch: null });
    expect(
      bands([
        from('z', 'design@m'),
        from('a', 'caveman@caveman'),
        from('b', 'design@m'),
        skill('own'),
      ]),
    ).toEqual([
      ['0:Personal skills 1', 'own'],
      ['0:From plugins 3'],
      ['1:caveman 1', 'a'],
      ['1:design 2', 'b', 'z'],
    ]);
  });

  it('should group skills by where they come from, project skills by project', () => {
    const got = bands([
      project('z', 'web'),
      skill('b'),
      project('y', 'api'),
      skill('a'),
      plugin('c', true),
    ]);
    expect(got).toEqual([
      ['0:Personal skills 2', 'a', 'b'],
      ['0:Project skills 2'],
      ['1:api 1', 'y'],
      ['1:web 1', 'z'],
      ['0:From plugins 1'],
      ['1:design 1', 'c'],
    ]);
  });

  it('should sort inside each band by the chosen column, either way, and put a missing value last', () => {
    const rows = [
      skill('a', { tokens: 30, usage: ran(2), verdict: 'BLOCK' }),
      skill('b', {
        tokens: 10,
        usage: ran(9),
        verdict: 'PASS',
        switch: { state: 'off', off_in: [], on_in: [], user_in: [] },
      }),
      skill('c', { tokens: 20, board_id: null, usage: null }),
      skill('d', {
        tokens: 20,
        usage: ran(5),
        verdict: 'REVIEW',
        switch: { state: 'some', off_in: ['web'], on_in: [], user_in: [] },
      }),
      project('e', 'api'),
    ];
    const order = (key: string, dir: 'asc' | 'desc') => bands(rows, key, dir)[0].slice(1);
    expect(order('name', 'asc')).toEqual(['a', 'b', 'c', 'd']);
    expect(order('name', 'desc')).toEqual(['d', 'c', 'b', 'a']);
    expect(order('on', 'asc'), 'on everywhere, off somewhere, off').toEqual(['a', 'c', 'd', 'b']);
    expect(order('on', 'desc')).toEqual(['b', 'd', 'a', 'c']);
    expect(order('check', 'asc'), 'pass, review, block, then not checked').toEqual([
      'b',
      'd',
      'a',
      'c',
    ]);
    expect(order('check', 'desc'), 'not checked stays last').toEqual(['a', 'd', 'b', 'c']);
    expect(order('runs30', 'desc')).toEqual(['b', 'd', 'a', 'c']);
    expect(order('runs30', 'asc'), 'none found counts as none').toEqual(['c', 'a', 'd', 'b']);
    expect(order('tokens', 'desc'), 'a tie goes by name').toEqual(['a', 'c', 'd', 'b']);
    expect(order('tokens', 'asc')).toEqual(['b', 'c', 'd', 'a']);
    expect(
      bands(rows, 'tokens', 'desc').map((b) => b[0]),
      'bands stay',
    ).toEqual(['0:Personal skills 4', '0:Project skills 1', '1:api 1']);
  });

  it('should name a check in the badge’s words, for filters, groups and the exported file', () => {
    expect(
      skillColumns(0).find((c) => c.id === 'check')!.text,
      'the column uses the same words',
    ).toBe(checkText);
    expect(checkText(skill('a', { verdict: 'REVIEW' }))).toBe('Review');
    expect(checkText(skill('b'))).toBe('Not checked');
    expect(checkText(skill('c', { board_id: null }))).toBe('Not on the board');
  });

  it('should start a column in its most useful direction', () => {
    expect(SKILL_SORT).toEqual({ id: 'name', desc: false });
    const first = Object.fromEntries(skillColumns(0).map((c) => [c.id, c.firstDir ?? 'asc']));
    expect(
      first,
      'made by you first, worst check first, most runs and context, least known first',
    ).toEqual({
      name: 'asc',
      on: 'asc',
      made: 'asc',
      check: 'desc',
      runs30: 'desc',
      runs60: 'desc',
      runs90: 'desc',
      runsAll: 'desc',
      last: 'desc',
      tokens: 'desc',
      listed: 'asc',
    });
  });
});

function ran(n: number): SkillUsage {
  return {
    uses: n,
    uses_30d: n,
    uses_60d: n,
    uses_90d: n,
    by_claude: n,
    by_command: 0,
    last_used: '',
    projects: [],
  };
}

/** The table's groups as shown: each group's heading ("depth:title count") and the names under it. */
function bands(skills: InventorySkill[], key = 'name', dir: 'asc' | 'desc' = 'asc'): string[][] {
  const rows = arranged(skillColumns(0), inNameOrder(skills), [{ id: key, desc: dir === 'desc' }]);
  return displayed(rows, SKILL_GROUPERS, new Set(), (s) => s.ref).reduce<string[][]>(
    (out, i) =>
      i.kind === 'group'
        ? [...out, [`${i.depth}:${i.title} ${i.count}`]]
        : [...out.slice(0, -1), [...out[out.length - 1], i.row.name]],
    [],
  );
}

describe('what Claude sees', () => {
  it('should say how much of a skill a recent chat showed', () => {
    expect(listedText(skill('a', { listed: 'name' }))).toBe('Name only');
    expect(listedText(skill('a', { listed: 'cut' }))).toBe('Part of it');
    expect(listedText(skill('a', { listed: 'full' }))).toBe('Description');
  });

  it('should tell a hidden skill from one that just was not in that chat', () => {
    expect(listedText(skill('a', { hidden: true }))).toBe('Hidden');
    expect(listedText(skill('a'))).toBe('Not listed');
  });

  const listing = {
    seen_at: '',
    project_name: 'p',
    tokens: 9,
    skills: 265,
    full: 55,
    cut: 0,
    name_only: 210,
    connector: 0,
  };

  it('should say what was left out, and nothing when it all fitted', () => {
    expect(listingLine(listing)).toBe('Claude was shown 265 skills: 210 by name only.');
    expect(listingLine({ ...listing, cut: 3 })).toContain(
      '210 by name only and 3 with part of the description',
    );
    expect(listingLine({ ...listing, name_only: 0 })).toBe('');
  });

  it('should sort the skills Claude knows least about first', () => {
    const column = skillColumns(0).find((c) => c.id === 'listed')!;
    const order = (['full', 'name', 'cut'] as const)
      .map((listed) => skill(listed, { listed }))
      .sort((a, b) => Number(column.value(a)) - Number(column.value(b)));
    expect(order.map((s) => s.name)).toEqual(['name', 'cut', 'full']);
  });

  it('should name user-only apart from off, and count nothing for it in every session', () => {
    const at = (over: object) =>
      skill('a', { switch: { state: 'user', off_in: [], on_in: [], user_in: [], ...over } });
    expect(onLine(at({}), 9)).toBe('User-only everywhere');
    expect(onLine(at({ on_in: ['web'] }), 9)).toBe('User-only, except in web');
    expect(onLine(at({ state: 'some', off_in: ['web'], user_in: ['api'] }), 9)).toBe(
      'Off in web, user-only in api',
    );
    expect(
      [at({}), at({ on_in: ['web'] }), at({ state: 'off', user_in: ['web'] })].map(onState),
    ).toEqual(['user', 'some', 'some']);
    expect([isOff(at({})), offSomewhere(at({})), userOnlySomewhere(at({}))]).toEqual([
      false,
      false,
      true,
    ]);
    expect(loadsEverywhere(at({ on_in: ['web'] }))).toBe(false);
  });

  it('should count the skills switched off and the user-only ones apart', () => {
    const at = (state: 'on' | 'off' | 'user') =>
      skill(state, { switch: { state, off_in: [], on_in: [], user_in: [] } });
    expect(switchedText([at('on')])).toBe('none is switched off anywhere.');
    expect(switchedText([at('off'), at('user'), at('user')])).toBe(
      '1 is switched off somewhere and 2 are user-only somewhere.',
    );
  });
});
