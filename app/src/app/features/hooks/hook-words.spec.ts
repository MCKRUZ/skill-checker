import { describe, expect, it } from 'vitest';
import { HookInfo, HookList } from '../../core/hook-models';
import { cellText, columnGrouper, displayed } from '../../shared/data-grid/grid-model';
import { arranged } from '../../shared/data-grid/grid-table.spec';
import {
  HOOK_GROUPERS,
  HOOK_SORT,
  eventWords,
  forText,
  headline,
  hookColumns,
  inMomentOrder,
  matchesSearch,
  offBecause,
  parseTimeout,
  stateOf,
  purposeSource,
  timeoutText,
  whereText,
  whyText,
} from './hook-words';

export function hook(over: Partial<HookInfo> = {}): HookInfo {
  return {
    id: 'f#PreToolUse#0#0',
    event: 'PreToolUse',
    matcher: 'Bash',
    type: 'command',
    command: 'node guard.js',
    detail: '',
    timeout: null,
    async: false,
    status_message: '',
    condition: '',
    file: 'C:/home/.claude/settings.json',
    group: 0,
    index: 0,
    version: 'v1',
    scope: 'user',
    project: '',
    project_name: '',
    plugin: '',
    plugin_on: null,
    plugin_differs: [],
    notes: [],
    editable: true,
    exec_form: false,
    can_turn_off: true,
    purpose: '',
    purpose_from: '',
    script: '',
    family: '',
    ...over,
  };
}

export function hookList(over: Partial<HookList> = {}): HookList {
  return { hooks: [], disabled_by: [], managed_only: false, aside: [], ...over };
}

describe('hook words', () => {
  it('should name each moment in plain words and keep unknown ones as they are', () => {
    expect(eventWords('PreToolUse')).toBe('Before Claude uses a tool');
    expect(eventWords('SomeNewEvent')).toBe('SomeNewEvent');
  });

  it('should say a hook for every tool says so, and a session hook with no limit says nothing', () => {
    expect(forText(hook({ matcher: '*' }))).toBe('Every tool');
    expect(forText(hook({ matcher: '.*' }))).toBe('Every tool');
    expect(forText(hook({ event: 'Stop', matcher: '' }))).toBe('');
    expect(forText(hook({ matcher: 'Edit|Write' }))).toBe('Edit|Write');
  });

  it('should say where each kind of hook lives', () => {
    expect(whereText(hook())).toBe('Yours, in every project');
    expect(whereText(hook({ scope: 'local', project_name: 'api' }))).toBe(
      'api, this computer only',
    );
    expect(whereText(hook({ scope: 'plugin', plugin: 'fmt@m' }))).toBe('fmt@m');
    expect(whereText(hook({ scope: 'managed' }))).toBe('Your organization');
  });

  it('should put problems first, then a plugin that is off, then notes worth a look', () => {
    const list = hookList();
    const problem = { level: 'problem' as const, code: 'missing_script', text: 'x' };
    const review = { level: 'review' as const, code: 'every_tool', text: 'y' };
    expect(stateOf(hook({ notes: [problem, review] }), list).tone).toBe('warn');
    expect(stateOf(hook({ plugin_on: false, scope: 'plugin' }), list).text).toBe('Plugin off');
    expect(
      stateOf(hook({ plugin_on: false, plugin_differs: ['a', 'b'], scope: 'plugin' }), list).text,
    ).toBe('Plugin on in 2 projects');
    expect(stateOf(hook({ notes: [review] }), list).text).toBe('Runs, worth a look');
    expect(stateOf(hook(), list)).toEqual({ text: 'Runs', tone: 'good' });
  });

  it('should say a hook is off when a settings file switches every hook off where it runs', () => {
    const inApi = hook({ scope: 'project', project: 'C:/api', project_name: 'api' });
    const off = hookList({ disabled_by: [{ file: 'f', scope: 'local', project_name: 'api' }] });
    expect(offBecause(inApi, off)).toContain('api’s settings');
    expect(offBecause(hook(), off), 'your own hooks still run in other projects').toBe('');
    const allOff = hookList({ disabled_by: [{ file: 'f', scope: 'user', project_name: '' }] });
    expect(stateOf(hook(), allOff).text).toBe('Off: all hooks are off');
    expect(offBecause(hook({ scope: 'managed' }), allOff), 'managed hooks still run').toBe('');
    expect(offBecause(hook(), hookList({ managed_only: true }))).toContain('organization');
  });

  it('should group by whose hook it is, local with projects, in the order moments come', () => {
    const got = bands([
      hook({ id: 'a', event: 'Stop' }),
      hook({ id: 'b', event: 'SessionStart' }),
      hook({ id: 'c', scope: 'local', project_name: 'api' }),
      hook({ id: 'd', scope: 'plugin', plugin: 'p@m' }),
      hook({ id: 'e', scope: 'managed' }),
    ]);
    expect(got).toEqual([
      ['Yours 2', 'b', 'a'],
      ['In projects 1', 'c'],
      ['From plugins 1', 'd'],
      ['From your organization 1', 'e'],
    ]);
  });

  it('should say what each group is and give it its own colour', () => {
    const [whose] = HOOK_GROUPERS;
    expect(HOOK_GROUPERS.length).toBe(1);
    expect(whose.text!('plugin')).toBe(
      'They run while their plugin is on and are only shown here.',
    );
    expect(['user', 'project', 'plugin', 'managed'].map((k) => whose.tone!(k))).toEqual([
      'blue',
      'green',
      'violet',
      'orange',
    ]);
  });

  it('should sort by any column either way, moments in the order they come in a session', () => {
    const list = hookList();
    const problem = { level: 'problem' as const, code: 'missing_script', text: 'x' };
    const rows = [
      hook({ id: 'stop', event: 'Stop', matcher: '' }),
      hook({ id: 'start', event: 'SessionStart', matcher: '', project_name: 'web' }),
      hook({ id: 'pre', matcher: 'Edit', notes: [problem] }),
      hook({ id: 'post', event: 'PostToolUse', matcher: 'Bash', plugin_on: false }),
    ];
    const order = (id: string, desc: boolean) =>
      arranged(hookColumns(list), inMomentOrder(rows), [{ id, desc }]).map((h) => h.id);
    expect(order('moment', false), 'not A to Z: Stop comes late').toEqual([
      'start',
      'pre',
      'post',
      'stop',
    ]);
    expect(order('moment', true)).toEqual(['stop', 'post', 'pre', 'start']);
    expect(order('for', false), 'no tool limit sorts last').toEqual([
      'post',
      'pre',
      'start',
      'stop',
    ]);
    expect(order('for', true), 'and last the other way too').toEqual([
      'pre',
      'post',
      'start',
      'stop',
    ]);
    expect(order('state', true), 'problems first, then the quiet ones').toEqual([
      'pre',
      'post',
      'start',
      'stop',
    ]);
  });

  it('should show, filter and export each column in the page’s own words', () => {
    const list = hookList();
    const words = (h: HookInfo) =>
      Object.fromEntries(hookColumns(list).map((c) => [c.id, cellText(c, h)]));
    expect(words(hook())).toEqual({
      why: 'node guard.js',
      moment: 'Before Claude uses a tool',
      for: 'Bash',
      family: 'No script',
      where: 'Yours, in every project',
      state: 'Runs',
    });
    const stop = hook({ event: 'Stop', matcher: '' });
    expect(words(stop)['for'], 'a hook with no tool limit says so').toBe('Every time');
    const byFor = columnGrouper(
      hookColumns(list).find((c) => c.id === 'for')!,
      [hook(), stop],
    );
    expect(byFor.order, 'grouping by it gives no nameless group').toEqual(['Bash', 'Every time']);
  });

  it('should open in session order and start each column in its most useful direction', () => {
    expect(HOOK_SORT).toEqual({ id: 'moment', desc: false });
    const columns = hookColumns(hookList());
    expect(Object.fromEntries(columns.map((c) => [c.id, c.firstDir ?? 'asc']))).toEqual({
      why: 'asc',
      moment: 'asc',
      for: 'asc',
      family: 'asc',
      where: 'asc',
      state: 'desc',
    });
    expect(columns.find((c) => c.id === 'why')!.hideable, 'what it is for always shows').toBe(
      false,
    );
    expect(columns.find((c) => c.id === 'state')!.filter).toBe('choice');
  });

  it('should sum up whose hooks there are', () => {
    expect(headline([hook(), hook(), hook({ scope: 'project' }), hook({ scope: 'plugin' })])).toBe(
      'You have 2 hooks of your own, 1 in projects, and plugins bring 1.',
    );
    expect(headline([hook()])).toBe('You have 1 hook of your own.');
  });

  it('should lead with the first sentence of why it is there, cut short at a word', () => {
    const guard = hook({
      purpose: 'Git Safety Hook: blocks dangerous git commands. It also checks pushes.',
      purpose_from: 'script',
      script: 'C:/home/.claude/hooks/quality-gates/git-safety.ps1',
    });
    expect(whyText(guard)).toBe('Git Safety Hook: blocks dangerous git commands.');
    expect(
      whyText(hook({ purpose: 'Forwards it to http://127.0.0.1:47821/hook when the HUD runs.' })),
    ).toBe('Forwards it to http://127.0.0.1:47821/hook when the HUD runs.');
    const long = whyText(hook({ purpose: 'word '.repeat(60).trim() }));
    expect(long.length).toBeLessThanOrEqual(111);
    expect(long.endsWith('word…')).toBe(true);
  });

  it('should fall back to the script’s name, then the command, when nothing says why', () => {
    expect(whyText(hook({ script: 'C:\\home\\.claude\\hooks\\guard.js' }))).toBe('guard.js');
    expect(whyText(hook())).toBe('node guard.js');
    expect(whyText(hook({ type: 'prompt', command: '', detail: 'Say hi' }))).toBe('Say hi');
  });

  it('should say where the words about a hook come from', () => {
    const script = 'C:/home/.claude/hooks/guard.js';
    expect(purposeSource(hook({ purpose: 'x', purpose_from: 'script', script }))).toBe(
      'From the note at the top of guard.js',
    );
    expect(purposeSource(hook({ purpose: 'x', purpose_from: 'prompt' }))).toBe(
      'The prompt it gives Claude',
    );
    const plugin = { scope: 'plugin' as const, plugin: 'fmt@market', purpose: 'x' };
    expect(purposeSource(hook({ ...plugin, purpose_from: 'hooks_file' }))).toBe(
      'From the fmt plugin’s hook file',
    );
    expect(purposeSource(hook({ ...plugin, purpose_from: 'plugin' }))).toBe(
      'From the fmt plugin’s description',
    );
    expect(purposeSource(hook({ purpose: 'x', purpose_from: 'status' }))).toBe(
      'What it shows while it runs',
    );
    expect(purposeSource(hook())).toBe('');
  });

  it('should group by the folder a script sits in, or the plugin it comes with', () => {
    const list = hookList();
    const family = hookColumns(list).find((c) => c.id === 'family')!;
    const rows = [
      hook({ id: 'a', family: 'quality-gates', script: 'x.ps1' }),
      hook({ id: 'b', family: 'fmt@market', scope: 'plugin', plugin: 'fmt@market' }),
      hook({ id: 'c' }),
    ];
    expect(rows.map((h) => cellText(family, h))).toEqual(['quality-gates', 'fmt', 'No script']);
    expect(columnGrouper(family, rows).order).toEqual(['fmt', 'quality-gates', 'No script']);
  });

  it('should find hooks by moment, command, plugin or project', () => {
    expect(matchesSearch(hook(), 'before claude')).toBe(true);
    expect(matchesSearch(hook({ purpose: 'Blocks risky pushes' }), 'risky')).toBe(true);
    expect(matchesSearch(hook({ family: 'quality-gates' }), 'gates')).toBe(true);
    expect(matchesSearch(hook(), 'GUARD')).toBe(true);
    expect(matchesSearch(hook({ plugin: 'fmt@m' }), 'fmt')).toBe(true);
    expect(matchesSearch(hook(), 'nothing like it')).toBe(false);
  });

  it('should read a timeout as whole seconds, empty for the default', () => {
    expect(parseTimeout('')).toBeNull();
    expect(parseTimeout(' 30 ')).toBe(30);
    expect(parseTimeout('0')).toBeUndefined();
    expect(parseTimeout('1.5')).toBeUndefined();
    expect(parseTimeout('3601')).toBeUndefined();
    expect(timeoutText(hook({ timeout: 1 }))).toBe('1 second');
    expect(timeoutText(hook())).toBe('Claude Code’s default');
  });
});

/** The table's groups as shown: each group's heading ("title count") and the ids under it. */
function bands(hooks: HookInfo[]): string[][] {
  return displayed(inMomentOrder(hooks), HOOK_GROUPERS, new Set(), (h) => h.id).reduce<string[][]>(
    (out, i) =>
      i.kind === 'group'
        ? [...out, [`${i.title} ${i.count}`]]
        : [...out.slice(0, -1), [...out[out.length - 1], i.row.id]],
    [],
  );
}
