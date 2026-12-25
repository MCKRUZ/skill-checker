import { describe, expect, it } from 'vitest';
import { ProfileItemView, ProfileSummary } from '../../core/profile-models';
import {
  PROFILE_SORT,
  changeText,
  turnOf,
  turned,
  countsText,
  differsText,
  inNameOrder,
  itemState,
  nameProblem,
  placeText,
  profileColumns,
  sections,
} from './profile-words';

export function profileSummary(over: Partial<ProfileSummary> = {}): ProfileSummary {
  return {
    id: 'pf_1',
    name: 'Writing day',
    scope: 'everywhere',
    place: 'Everywhere',
    counts: { skill: 2, plugin: 1, server: 0 },
    created_at: '2026-12-16T10:00:00+00:00',
    updated_at: '2026-12-16T10:00:00+00:00',
    applied_at: null,
    last_batch: null,
    ...over,
  };
}

export function item(over: Partial<ProfileItemView> = {}): ProfileItemView {
  return {
    kind: 'skill',
    name: 'tdd',
    label: 'tdd',
    on: true,
    user_only: false,
    now: 'on',
    change: false,
    ...over,
  };
}

describe('profile words', () => {
  it('should count what a profile holds in apply order, leaving out empty kinds', () => {
    expect(countsText(profileSummary())).toBe('2 skills · 1 plugin');
    expect(countsText(profileSummary({ counts: { skill: 0, plugin: 0, server: 1 } }))).toBe(
      '1 MCP server',
    );
    expect(countsText(profileSummary({ counts: { skill: 0, plugin: 0, server: 0 } }))).toBe(
      'No switches',
    );
  });

  it('should say where it applies', () => {
    expect(placeText(profileSummary())).toBe('Everywhere');
    expect(placeText(profileSummary({ scope: 'C:/repos/a', place: 'proj-a' }))).toBe('In proj-a');
  });

  it('should say how a switch stands against the profile', () => {
    expect(itemState(item())).toEqual({ tone: 'quiet', text: '' });
    expect(itemState(item({ on: false, change: true }))).toEqual({ tone: 'warn', text: 'Now on' });
    expect(itemState(item({ now: null })).text).toBe('Not found now');
    expect(itemState(item({ kind: 'server', now: 'mixed', change: true })).text).toBe(
      'Now on in some projects only',
    );
  });

  it('should group switches by kind, servers before plugins, filtered and in name order', () => {
    const got = sections(
      [
        item({ kind: 'plugin', name: 'p@m', label: 'p@m' }),
        item({ name: 'zeta', label: 'zeta' }),
        item({ name: 'alpha', label: 'alpha' }),
        item({ kind: 'server', name: 'user:gh', label: 'gh' }),
      ],
      '',
    );
    expect(got.map((s) => [s.title, s.items.map((i) => i.label)])).toEqual([
      ['Skills', ['alpha', 'zeta']],
      ['MCP servers', ['gh']],
      ['Plugins', ['p@m']],
    ]);
    expect(
      sections([item({ label: 'alpha' }), item({ label: 'beta' })], 'ALP')[0].items.length,
    ).toBe(1);
  });

  it('should word a change and count the differences', () => {
    expect(changeText({ kind: 'server', label: 'gh', on: false, user_only: false })).toBe(
      'Switch the MCP server gh off',
    );
    expect(differsText([item(), item({ change: true }), item({ change: true })])).toBe(
      '2 switches differ from what is on now.',
    );
    expect(differsText([item()])).toBe('');
  });

  it('should give the table a column for the name, where, the switches and the last apply', () => {
    const now = Date.parse('2026-12-16T12:00:00+00:00');
    const cols = profileColumns(now);
    expect(cols.map((c) => [c.id, c.header, c.fold ?? ''])).toEqual([
      ['name', 'Profile', ''],
      ['where', 'Where', 'wide'],
      ['switches', 'Switches', 'wide'],
      ['applied', 'Last applied', 'roomy'],
    ]);
    const col = (id: string) => cols.find((c) => c.id === id)!;
    const p = profileSummary({ applied_at: '2026-12-16T09:00:00+00:00' });
    expect(col('where').value(p)).toBe('Everywhere');
    expect(col('where').filter).toBe('choice');
    expect(col('switches').value(p)).toBe(3);
    expect(col('switches').text!(p)).toBe('2 skills · 1 plugin');
    expect(col('switches').firstDir).toBe('desc');
    expect(col('applied').value(p)).toBe(Date.parse('2026-12-16T09:00:00+00:00'));
    expect(col('applied').text!(p)).toBe('3 h ago');
    expect(col('applied').firstDir).toBe('desc');
    expect(col('applied').value(profileSummary()), 'never applied sorts last').toBeNull();
    expect(col('applied').text!(profileSummary())).toBe('Never');
    expect(PROFILE_SORT).toEqual({ id: 'name', desc: false });
  });

  it('should list profiles A to Z, ties by id', () => {
    const got = inNameOrder([
      profileSummary({ id: 'pf_3', name: 'Writing' }),
      profileSummary({ id: 'pf_2', name: 'quiet' }),
      profileSummary({ id: 'pf_1', name: 'Writing' }),
    ]);
    expect(got.map((p) => p.id)).toEqual(['pf_2', 'pf_1', 'pf_3']);
  });

  it('should check a name before asking the engine', () => {
    expect(nameProblem('  Quiet   day ')).toBe('');
    expect(nameProblem('   ')).toContain('up to 80');
    expect(nameProblem('x'.repeat(81))).toContain('up to 80');
  });

  it('should turn a skill through on, user-only and off, and anything else through on and off', () => {
    const on = item({ now: 'user' });
    const user = turned(on);
    const off = turned(user);
    expect([on, user, off, turned(off)].map(turnOf)).toEqual(['on', 'user', 'off', 'on']);
    expect([user.change, off.change]).toEqual([false, true]);
    const plugin = turned(item({ kind: 'plugin' }));
    expect([turnOf(plugin), turnOf(turned(plugin))]).toEqual(['off', 'on']);
    expect(itemState(item({ now: 'user', change: true })).text).toBe('Now user-only');
    expect(changeText({ kind: 'skill', label: 'tdd', on: false, user_only: true })).toBe(
      'Switch the skill tdd to user-only',
    );
  });
});
