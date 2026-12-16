import { describe, expect, it } from 'vitest';
import { HookInfo, HookList } from '../../core/hook-models';
import {
  eventWords,
  forText,
  headline,
  matchesSearch,
  offBecause,
  parseTimeout,
  sections,
  stateOf,
  timeoutText,
  whereText,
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
    can_turn_off: true,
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
    const got = sections([
      hook({ id: 'a', event: 'Stop' }),
      hook({ id: 'b', event: 'SessionStart' }),
      hook({ id: 'c', scope: 'local', project_name: 'api' }),
      hook({ id: 'd', scope: 'plugin', plugin: 'p@m' }),
    ]);
    expect(got.map((s) => s.scope)).toEqual(['user', 'project', 'plugin']);
    expect(got[0].items.map((h) => h.id)).toEqual(['b', 'a']);
    expect(got[1].items.map((h) => h.id)).toEqual(['c']);
  });

  it('should sum up whose hooks there are', () => {
    expect(headline([hook(), hook(), hook({ scope: 'project' }), hook({ scope: 'plugin' })])).toBe(
      'You have 2 hooks of your own, 1 in projects, and plugins bring 1.',
    );
    expect(headline([hook()])).toBe('You have 1 hook of your own.');
  });

  it('should find hooks by moment, command, plugin or project', () => {
    expect(matchesSearch(hook(), 'before claude')).toBe(true);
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
