import { TestBed } from '@angular/core/testing';
import { describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { SetWhere, SkillSetInfo } from '../../core/skill-inventory-models';
import { SetSwitchPanel } from './set-switch-panel';
import { setIntro, setState } from './set-words';
import { skill } from './skill.rig';

const A = 'C:\\R\\vs2026-fundamentals';
const B = 'C:\\R\\c-sharp-14';
const SUITE: SkillSetInfo = {
  kind: 'suite',
  title: 'pluralsight-skill',
  lead: 'pluralsight-skill',
  plugin: '',
  count: 4,
};
const PLUGIN: SkillSetInfo = {
  kind: 'plugin',
  title: 'mattpocock-skills',
  lead: null,
  plugin: 'mattpocock-skills@claude-plugins-official',
  count: 27,
};

function where(info: SkillSetInfo, over: Partial<SetWhere> = {}): SetWhere {
  return {
    ...info,
    base: 'on',
    except_in: [],
    rest: 'off',
    projects: [
      { path: A, name: 'vs2026-fundamentals', parent: '~\\R' },
      { path: B, name: 'c-sharp-14', parent: '~\\R' },
    ],
    user_only: info.kind !== 'plugin',
    start_rest: 'off',
    own_project: '',
    members: [
      { ref: 'r1', name: 'ps-script', follows: true },
      { ref: 'r2', name: 'ps-slides', follows: true },
      { ref: 'r3', name: 'ps-audio', follows: false },
    ],
    changes: [],
    ...over,
  };
}

const PREVIEW = { allowed: true, reason: '', steps: ['It will be off everywhere.'], notes: [] };

async function setup(info: SkillSetInfo, answer: SetWhere) {
  const call = vi.fn(async (method: string, _params?: unknown) =>
    method === 'switch.set.where' ? answer : method === 'switch.set.preview' ? PREVIEW : {},
  );
  TestBed.configureTestingModule({
    providers: [
      { provide: Engine, useValue: { call } },
      { provide: Notifier, useValue: { error: vi.fn() } },
    ],
  });
  const f = TestBed.createComponent(SetSwitchPanel);
  f.componentRef.setInput('skill', skill('pluralsight-skill', { set: info }));
  const settle = async () => {
    await f.whenStable();
    f.detectChanges();
    await f.whenStable();
    f.detectChanges();
  };
  await settle();
  const el = f.nativeElement as HTMLElement;
  const press = async (text: string) => {
    [...el.querySelectorAll('button')].find((b) => b.textContent?.includes(text))!.click();
    await settle();
  };
  const radio = (text: string) =>
    [...el.querySelectorAll('.modes label')]
      .find((l) => l.textContent?.includes(text))
      ?.querySelector('input') as HTMLInputElement | undefined;
  const sent = (method: string) => call.mock.calls.filter((c) => c[0] === method).map((c) => c[1]);
  const show = async (name: string, set: SkillSetInfo) => {
    f.componentRef.setInput('skill', skill(name, { set }));
    await settle();
  };
  return { el, press, radio, sent, settle, show };
}

describe('SetSwitchPanel', () => {
  it('should name the skills that move with the suite and the ones that keep their own setting', async () => {
    const { el } = await setup(SUITE, where(SUITE));
    expect(el.textContent).toContain('Moves together (3): pluralsight-skill, ps-script, ps-slides');
    expect(el.textContent).toContain('Keeps its own setting (1): ps-audio');
    expect(el.textContent).toContain('On everywhere');
  });

  it('should save the choice for the whole set by the skill shown', async () => {
    const { el, press, radio, sent, settle } = await setup(SUITE, where(SUITE));
    await press('Choose where the suite is on');
    radio('Off everywhere')!.click();
    await settle();
    expect(sent('switch.set.preview').at(-1)).toEqual({
      ref: 'C:\\Users\\u\\.claude\\skills#pluralsight-skill',
      base: 'off',
      except_in: [],
      rest: 'off',
    });
    [...el.querySelectorAll('button')].find((b) => b.textContent?.includes('Save'))!.click();
    await settle();
    expect(sent('switch.set.apply')).toHaveLength(1);
  });

  it('should close the picker when a skill of another set is shown, so no choice is saved for the wrong set', async () => {
    const { el, press, radio, show, settle } = await setup(SUITE, where(SUITE));
    await press('Choose where the suite is on');
    radio('Off everywhere')!.click();
    await settle();
    await show('wayfinder', PLUGIN);
    expect(el.querySelector('sc-where-editor')).toBeNull();
  });

  it('should tell a plugin switched off as off, and a set choice in its own words, in the history', async () => {
    const changes = [
      {
        id: 'c2',
        section: 'enabledPlugins' as const,
        name: 'mattpocock-skills@claude-plugins-official',
        file: 'settings.json',
        project: '',
        before: true,
        after: false,
        source: 'skillcheck' as const,
        texts: ['Switch the plugin off everywhere.'],
        at: '2026-12-26T10:00:00Z',
        undone_at: null,
        batch: null,
      },
      {
        id: 'c1',
        section: 'skillOverrides' as const,
        name: 'pluralsight-skill',
        file: 'settings.json',
        project: '',
        before: null,
        after: 'off',
        source: 'skillcheck' as const,
        texts: [
          'pluralsight-skill will be on only in vs2026-fundamentals, and off everywhere else.',
        ],
        at: '2026-12-25T10:00:00Z',
        undone_at: null,
        batch: 'sws_1',
      },
    ];
    const { el } = await setup(PLUGIN, where(PLUGIN, { changes }));
    expect(el.textContent).toContain('Plugin switched off everywhere');
    expect(el.textContent).toContain(
      'pluralsight-skill set to be on only in vs2026-fundamentals, and off everywhere else',
    );
  });

  it('should offer no user-only for a plugin, since Claude Code has none', async () => {
    const { press, radio, el } = await setup(PLUGIN, where(PLUGIN));
    await press('Choose where the plugin is on');
    expect(radio('User-only everywhere')).toBeUndefined();
    expect(radio('On only in the projects I tick')).toBeDefined();
    expect(el.querySelector('.rest')).toBeNull();
  });
});

describe('set words', () => {
  it('should say a plugin moves every skill and a suite keeps the ones set another way', () => {
    expect(setIntro(PLUGIN)).toContain('all 27 move with it');
    expect(setIntro({ ...PLUGIN, count: 1 })).toContain('the plugin’s only skill');
    expect(setIntro(SUITE)).toContain('pluralsight-skill holds 3 other skills');
    expect(setIntro(SUITE)).toContain('keeps its own setting');
  });

  it('should read where the set is on in a few words', () => {
    expect(setState(where(SUITE, { base: 'off', except_in: [A] }))).toBe(
      'On only in vs2026-fundamentals',
    );
    expect(setState(where(SUITE, { except_in: [A, B] }))).toBe(
      'On everywhere except vs2026-fundamentals and c-sharp-14',
    );
    expect(setState(where(SUITE, { base: 'off', rest: 'user' }))).toBe('User-only everywhere');
    expect(setState(where(SUITE, { base: 'off', rest: 'mixed' }))).toBe(
      'Off in some places and user-only in others',
    );
    expect(setState(where(PLUGIN, { own_project: 'C:\\R\\proj', base: 'off' }))).toBe(
      'Off in proj',
    );
  });
});
