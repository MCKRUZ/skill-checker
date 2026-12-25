import { TestBed } from '@angular/core/testing';
import { describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { SkillDetail, SkillWhere, SwitchChange } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { OTHER_FOLDERS } from '../../shared/project-groups';
import { SwitchPanel } from './switch-panel';

const A = 'C:\\R\\executive-eye';
const B = 'C:\\R\\matthewkruczek-ai';
const WHERE: SkillWhere = {
  base: 'off',
  except_in: [A],
  rest: 'off',
  projects: [
    { path: A, name: 'executive-eye', parent: '~\\R' },
    { path: B, name: 'matthewkruczek-ai', parent: '~\\R' },
    { path: 'D:\\', name: 'D:\\', parent: '', group: 'other' },
  ],
};
const PREVIEW = {
  allowed: true,
  reason: '',
  steps: ['It will be on only in executive-eye.'],
  notes: [],
};

function skill(over: Partial<SkillDetail> = {}): SkillDetail {
  return {
    id: 's1',
    name: 'executive-eye',
    origin: { applies: 'global', via: 'own' },
    switch: { state: 'off', off_in: [], on_in: ['executive-eye'], user_in: [] },
    switch_changes: [] as SwitchChange[],
    ...over,
  } as SkillDetail;
}

async function setup(detail = skill(), where = WHERE) {
  const call = vi.fn(async (method: string, _params?: unknown) =>
    method === 'switch.skill.where' ? where : method === 'switch.skill.set.preview' ? PREVIEW : {},
  );
  TestBed.configureTestingModule({
    providers: [
      { provide: Engine, useValue: { call } },
      { provide: Notifier, useValue: { error: vi.fn() } },
    ],
  });
  const f = TestBed.createComponent(SwitchPanel);
  f.componentRef.setInput('skill', detail);
  await f.whenStable();
  const el = f.nativeElement as HTMLElement;
  const settle = async () => {
    await f.whenStable();
    f.detectChanges();
  };
  const press = async (text: string) => {
    [...el.querySelectorAll('button')].find((b) => b.textContent?.includes(text))!.click();
    await settle();
  };
  const radio = (text: string) =>
    [...el.querySelectorAll('.modes label')]
      .find((l) => l.textContent?.includes(text))!
      .querySelector('input') as HTMLInputElement;
  const box = (name: string) =>
    [...el.querySelectorAll('.projects label')]
      .find((l) => l.textContent?.includes(name))
      ?.querySelector('input') as HTMLInputElement | undefined;
  const sent = (method: string) => call.mock.calls.filter((c) => c[0] === method).map((c) => c[1]);
  return { el, call, press, radio, box, sent, settle };
}

describe('SwitchPanel', () => {
  it('should open on the current choice, saying it is how things are now', async () => {
    const { el, press, radio, box, sent } = await setup();
    await press("Choose where it's on");
    expect(radio('On only in').checked).toBe(true);
    expect(box('executive-eye')!.checked).toBe(true);
    expect(box('matthewkruczek-ai')!.checked).toBe(false);
    expect(el.textContent).toContain('This is how it is now');
    expect(el.querySelector('.bad')).toBeNull();
    expect(sent('switch.skill.set.preview')).toEqual([]);
    const save = [...el.querySelectorAll('button')].find((b) => b.textContent?.includes('Save'))!;
    expect(save.disabled).toBe(true);
  });

  it('should save every ticked project as one choice', async () => {
    const { el, press, box, sent, settle } = await setup();
    await press("Choose where it's on");
    box('matthewkruczek-ai')!.click();
    await settle();
    const want = { skill_id: 's1', base: 'off', except_in: [A, B], rest: 'off' };
    expect(sent('switch.skill.set.preview').at(-1)).toEqual(want);
    await press('Save');
    expect(sent('switch.skill.set.apply')).toEqual([want]);
    expect(el.querySelector('[role=region]')).toBeNull();
  });

  it('should save user-only everywhere, saying the name still runs it', async () => {
    const { el, press, radio, sent, settle } = await setup();
    await press("Choose where it's on");
    expect(el.textContent).toContain('typing /executive-eye still runs it');
    radio('User-only everywhere').click();
    await settle();
    expect(el.querySelector('.rest')).toBeNull();
    await press('Save');
    expect(sent('switch.skill.set.apply')).toEqual([
      { skill_id: 's1', base: 'off', except_in: [], rest: 'user' },
    ]);
  });

  it('should let the places where it is not on be user-only instead of off', async () => {
    const { el, press, sent, settle } = await setup();
    await press("Choose where it's on");
    const [off, user] = [...el.querySelectorAll<HTMLInputElement>('.rest input')];
    expect([off.checked, user.checked]).toEqual([true, false]);
    user.click();
    await settle();
    expect(el.textContent).not.toContain('This is how it is now');
    expect(sent('switch.skill.set.preview')).toEqual([
      { skill_id: 's1', base: 'off', except_in: [A], rest: 'user' },
    ]);
  });

  it('should say when it is off in some places and user-only in others', async () => {
    const { el, press, sent } = await setup(skill(), { ...WHERE, rest: 'mixed' });
    await press("Choose where it's on");
    expect(el.textContent).toContain('off in some places and user-only in others');
    expect(el.textContent).not.toContain('This is how it is now');
    expect(sent('switch.skill.set.preview')).toHaveLength(1);
  });

  it('should open a mix on what the skill is everywhere, so Save alone never turns it off', async () => {
    const user = skill({ switch: { state: 'user', off_in: ['x'], on_in: [], user_in: [] } });
    const all = await setup(user, { ...WHERE, except_in: [], rest: 'mixed' });
    await all.press("Choose where it's on");
    expect(all.radio('User-only everywhere').checked).toBe(true);
    TestBed.resetTestingModule();
    const some = await setup(user, { ...WHERE, rest: 'mixed' });
    await some.press("Choose where it's on");
    expect(some.radio('On only in').checked).toBe(true);
    expect(some.sent('switch.skill.set.preview')).toEqual([
      { skill_id: 's1', base: 'off', except_in: [A], rest: 'user' },
    ]);
  });

  it('should keep the ticks of each mode apart, since they mean opposite things', async () => {
    const { press, radio, box, sent, settle } = await setup();
    await press("Choose where it's on");
    radio('except in the projects').click();
    await settle();
    expect(box('executive-eye')!.checked).toBe(false);
    expect(sent('switch.skill.set.preview').at(-1)).toEqual({
      skill_id: 's1',
      base: 'on',
      except_in: [],
      rest: 'off',
    });
    radio('Off everywhere').click();
    await settle();
    expect(box('executive-eye')).toBeUndefined();
  });

  it('should list the other folders after the projects, under their own heading', async () => {
    const { el, press } = await setup();
    await press("Choose where it's on");
    const items = [...el.querySelectorAll('.projects li')].map((li) =>
      (li.querySelector('.name') ?? li).textContent?.trim(),
    );
    expect(items).toEqual(['Projects', 'executive-eye', 'matthewkruczek-ai', OTHER_FOLDERS, 'D:\\']);
  });

  it('should narrow the project list to what is typed', async () => {
    const { el, press, box, settle } = await setup();
    await press("Choose where it's on");
    const find = el.querySelector('input[type=search]') as HTMLInputElement;
    find.value = 'MATTHEW';
    find.dispatchEvent(new Event('input'));
    await settle();
    expect(box('matthewkruczek-ai')).toBeDefined();
    expect(box('executive-eye')).toBeUndefined();
    expect(el.textContent).toContain('some may be hidden by the search');
  });

  it("should offer a project's own skill only on, user-only or off there", async () => {
    const own = skill({
      origin: { applies: 'project', project: 'C:\\R\\proj-a' },
      switch: { state: 'on', off_in: [], on_in: [], user_in: [] },
    });
    const { el, press, radio } = await setup(own, { base: 'on', except_in: [], rest: 'off', projects: [] });
    await press("Choose where it's on");
    expect([...el.querySelectorAll('.modes label')].map((l) => l.textContent?.trim())).toEqual([
      'On in proj-a',
      'User-only in proj-a',
      'Off in proj-a',
    ]);
    expect(radio('On in proj-a').checked).toBe(true);
    expect(el.querySelector('.projects')).toBeNull();
  });

  it('should list a choice once and undo it as one', async () => {
    const at = '2026-12-22T10:00:00Z';
    const row = (id: string, project: string, after: string): SwitchChange =>
      ({
        id,
        section: 'skillOverrides',
        name: 'executive-eye',
        file: 'f',
        project,
        before: null,
        after,
        source: 'skillcheck',
        texts: [],
        at,
        undone_at: null,
        batch: 'swb1',
      }) as SwitchChange;
    const { el, press, sent } = await setup(
      skill({ switch_changes: [row('c2', A, 'on'), row('c1', '', 'off')] }),
    );
    const lines = el.querySelectorAll('.changes li');
    expect(lines.length).toBe(1);
    expect(lines[0].textContent).toContain('Switched off everywhere, on in executive-eye');
    await press('Undo');
    expect(sent('switch.undo')).toEqual([{ change_id: 'c2' }]);
  });
});
