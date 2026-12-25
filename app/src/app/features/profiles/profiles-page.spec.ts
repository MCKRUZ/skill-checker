import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { ProfileList, ProfilePreview, ProfileView } from '../../core/profile-models';
import { item, profileSummary } from './profile-words.spec';
import { ProfilesPage } from './profiles-page';

const VIEW: ProfileView = {
  ...profileSummary(),
  items: [
    item({ name: 'tdd', label: 'tdd' }),
    item({ name: 'docs', label: 'docs', on: false, now: 'on', change: true }),
    item({ kind: 'plugin', name: 'p1@m', label: 'p1@m' }),
  ],
};

const PREVIEW: ProfilePreview = {
  profile_id: 'pf_1',
  changes: [
    {
      kind: 'skill',
      name: 'docs',
      label: 'docs',
      on: false,
      user_only: false,
      allowed: true,
      reason: '',
      steps: ['x'],
    },
    {
      kind: 'plugin',
      name: 'p1@m',
      label: 'p1@m',
      on: false,
      user_only: false,
      allowed: false,
      reason: 'It belongs to another project.',
      steps: [],
    },
  ],
  missing: [],
};

/** A second profile, after Writing day A to Z, holding fewer switches and applied once. */
const ZEN = profileSummary({
  id: 'pf_2',
  name: 'Zen day',
  scope: 'C:/repos/a',
  place: 'proj-a',
  counts: { skill: 1, plugin: 0, server: 0 },
  applied_at: '2026-12-16T09:00:00+00:00',
});

class FakeEngine {
  readonly calls: { method: string; params: Record<string, unknown> }[] = [];
  private handler: (e: EngineEvent) => void = () => undefined;
  reply: ProfileList = {
    profiles: [profileSummary()],
    projects: [{ path: 'C:/repos/a', name: 'proj-a' }],
  };
  on(handler: (e: EngineEvent) => void): () => void {
    this.handler = handler;
    return () => undefined;
  }
  emit(event: string, data: Record<string, unknown>): void {
    this.handler({ event, data } as EngineEvent);
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    const replies: Record<string, unknown> = {
      'profiles.list': this.reply,
      'profiles.get': params['profile_id'] === ZEN.id ? { ...VIEW, ...ZEN } : VIEW,
      'profiles.update': VIEW,
      'profiles.capture': { ...VIEW, id: 'pf_2', name: 'New', left_out: [] },
      'profiles.preview': PREVIEW,
      'profiles.apply': { id: 'job_1', kind: 'profile', status: 'running' },
    };
    return Promise.resolve((replies[method] ?? {}) as T);
  }
}

async function setup(engine = new FakeEngine()) {
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: engine }],
  });
  const fixture = TestBed.createComponent(ProfilesPage);
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await new Promise((r) => setTimeout(r));
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  const button = (text: string) =>
    [...el().querySelectorAll<HTMLButtonElement>('button')].find(
      (b) => b.textContent!.trim() === text,
    );
  const detail = () => el().querySelector('.detail')!.textContent!.replace(/\s+/g, ' ');
  const heading = () => el().querySelector('.detail h2')!.textContent!.trim();
  const rows = () => [...el().querySelectorAll('button.row')].map((b) => b.textContent!.trim());
  const type = (selector: string, value: string) => {
    const input = el().querySelector<HTMLInputElement>(selector)!;
    input.value = value;
    input.dispatchEvent(new Event('input'));
  };
  await settle();
  return { el, settle, button, detail, heading, rows, type, engine };
}

/** The page with Writing day and Zen day. */
function twoProfiles() {
  const engine = new FakeEngine();
  engine.reply = { ...engine.reply, profiles: [ZEN, profileSummary()] };
  return setup(engine);
}

describe('ProfilesPage', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it('should open the first profile with its switches by kind and what differs', async () => {
    const { el, detail } = await setup();
    expect(detail()).toContain('Writing day');
    expect(detail()).toContain('Everywhere · 2 skills · 1 plugin');
    expect(detail()).toContain('1 switch differs from what is on now.');
    expect(detail()).toContain('Now on');
    const heads = [...el().querySelectorAll('.switches h3')].map((h) => h.textContent!.trim());
    expect(heads).toEqual(['Skills 2', 'Plugins 1']);
  });

  it('should save a new profile from what is on now, and check the name first', async () => {
    const { el, button, settle, type, engine } = await setup();
    button('Save profile')!.click();
    await settle();
    expect(el().querySelector('.new [role="alert"]')!.textContent).toContain('up to 80');
    expect(engine.calls.some((c) => c.method === 'profiles.capture')).toBe(false);
    type('#new-name', 'Quiet day');
    const scope = el().querySelector<HTMLSelectElement>('#new-scope')!;
    scope.value = 'C:/repos/a';
    scope.dispatchEvent(new Event('change'));
    el().querySelectorAll<HTMLInputElement>('.new input[type="checkbox"]')[2].click();
    await settle();
    button('Save profile')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'profiles.capture')!.params).toEqual({
      name: 'Quiet day',
      scope: 'C:/repos/a',
      kinds: ['skill', 'server'],
    });
  });

  it('should flip and drop switches, then save them', async () => {
    const { el, settle, button, engine } = await setup();
    el().querySelector<HTMLButtonElement>('[aria-label="tdd: on in this profile"]')!.click();
    await settle();
    expect(el().querySelector('[aria-label="tdd: user-only in this profile"]')).not.toBeNull();
    el().querySelector<HTMLButtonElement>('[aria-label="docs: off in this profile"]')!.click();
    await settle();
    expect(el().querySelector('[aria-label="docs: on in this profile"]')).not.toBeNull();
    expect(button('Apply…')!.disabled, 'apply waits for the changes to be saved').toBe(true);
    el().querySelector<HTMLButtonElement>('[aria-label="Drop p1@m from this profile"]')!.click();
    await settle();
    button('Save changes')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'profiles.update')!.params).toEqual({
      profile_id: 'pf_1',
      items: [
        { kind: 'skill', name: 'tdd', on: false, user_only: true },
        { kind: 'skill', name: 'docs', on: true, user_only: false },
      ],
    });
  });

  it('should show what applying changes, apply it as a job and offer Undo', async () => {
    const { settle, button, detail, el, engine } = await setup();
    button('Apply…')!.click();
    await settle();
    expect(detail()).toContain('Switch the skill docs off');
    expect(detail()).toContain('Left as it is: It belongs to another project.');
    button('Apply 1 change')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'profiles.apply')!.params).toEqual({
      profile_id: 'pf_1',
    });
    engine.emit('job.finished', {
      id: 'job_1',
      job: 'job_1',
      kind: 'profile',
      status: 'done',
      title: 'Apply the profile Writing day',
      result: {
        batch: 'batch_1',
        changed: 1,
        skipped: [],
        text: 'Applied Writing day: 1 switch changed',
      },
    });
    await settle();
    expect(el().querySelector('.undo-bar')!.textContent).toContain('Applied Writing day');
    button('Undo')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'profiles.undo')!.params).toEqual({
      batch: 'batch_1',
    });
  });

  it('should delete a profile only after asking', async () => {
    const { button, settle, engine } = await setup();
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    button('Delete')!.click();
    await settle();
    expect(engine.calls.some((c) => c.method === 'profiles.delete')).toBe(false);
    ask.mockReturnValue(true);
    button('Delete')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'profiles.delete')!.params).toEqual({
      profile_id: 'pf_1',
    });
  });

  it('should list profiles A to Z and sort by every column, either way', async () => {
    const { el, settle, rows } = await twoProfiles();
    expect(rows()).toEqual(['Writing day', 'Zen day']);
    const heads = [...el().querySelectorAll<HTMLButtonElement>('thead button.sort')];
    expect(heads.map((b) => b.textContent!.trim())).toEqual([
      'Profile',
      'Where',
      'Switches',
      'Last applied',
    ]);
    expect(el().querySelectorAll('thead th[aria-sort]').length).toBe(4);
    heads[2].click();
    await settle();
    expect(rows(), 'most switches first').toEqual(['Writing day', 'Zen day']);
    heads[2].click();
    await settle();
    expect(rows()).toEqual(['Zen day', 'Writing day']);
    heads[3].click();
    await settle();
    expect(rows(), 'latest apply first, never applied last').toEqual(['Zen day', 'Writing day']);
  });

  it('should open the profile a sort puts first when none was picked', async () => {
    const { el, settle, heading, detail } = await twoProfiles();
    expect(heading()).toBe('Writing day');
    el().querySelector<HTMLButtonElement>('thead button.sort')!.click();
    await settle();
    expect(heading()).toBe('Zen day');
    expect(detail()).toContain('In proj-a · 1 skill');
    expect(detail()).not.toContain('Reading it…');
  });

  it('should move the selection with the arrow keys', async () => {
    const { el, settle, heading } = await twoProfiles();
    el()
      .querySelector('button.row[aria-current="true"]')!
      .dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    await settle();
    expect(heading()).toBe('Zen day');
    expect(document.activeElement?.textContent?.trim()).toBe('Zen day');
  });

  it('should keep unsaved switches when the person stays on the profile', async () => {
    const { el, settle, heading, detail } = await twoProfiles();
    el().querySelector<HTMLButtonElement>('[aria-label="tdd: on in this profile"]')!.click();
    await settle();
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    el().querySelector<HTMLButtonElement>('button.row[data-ref="pf_2"]')!.click();
    await settle();
    expect(ask).toHaveBeenCalledWith('Drop your unsaved changes to this profile?');
    expect(heading()).toBe('Writing day');
    expect(detail()).toContain('Unsaved changes');
  });

  it('should keep the profile being edited open when a sort shows another first', async () => {
    const { el, settle, heading, detail, rows } = await twoProfiles();
    el().querySelector<HTMLButtonElement>('[aria-label="tdd: on in this profile"]')!.click();
    await settle();
    el().querySelector<HTMLButtonElement>('thead button.sort')!.click();
    await settle();
    expect(rows()[0]).toBe('Zen day');
    expect(heading()).toBe('Writing day');
    expect(detail()).toContain('Unsaved changes');
    expect(el().querySelector('[aria-label="tdd: user-only in this profile"]')).not.toBeNull();
  });

  it('should keep a new name being typed when a sort shows another profile first', async () => {
    const { el, settle, button } = await twoProfiles();
    button('Rename')!.click();
    await settle();
    el().querySelector<HTMLButtonElement>('thead button.sort')!.click();
    await settle();
    expect(el().querySelector<HTMLInputElement>('#rename')!.value).toBe('Writing day');
    expect(el().querySelector('.detail .where')!.textContent).toContain('Everywhere');
  });

  it('should keep the profile being edited open when a column filter hides it', async () => {
    const { el, settle, heading, detail, rows, button } = await twoProfiles();
    el().querySelector<HTMLButtonElement>('[aria-label="tdd: on in this profile"]')!.click();
    await settle();
    button('Filters')!.click();
    await settle();
    const name = el().querySelector<HTMLInputElement>('tr.filters input')!;
    name.value = 'Zen';
    name.dispatchEvent(new Event('input'));
    await settle();
    expect(rows()).toEqual(['Zen day']);
    expect(heading()).toBe('Writing day');
    expect(detail()).toContain('Unsaved changes');
  });

  it('should keep a new name being typed when a column filter hides the profile', async () => {
    const { el, settle, button } = await twoProfiles();
    button('Rename')!.click();
    await settle();
    button('Filters')!.click();
    await settle();
    const name = el().querySelector<HTMLInputElement>('tr.filters input')!;
    name.value = 'Zen';
    name.dispatchEvent(new Event('input'));
    await settle();
    expect(el().querySelector<HTMLInputElement>('#rename')!.value).toBe('Writing day');
  });

  it('should say there are no profiles yet when there are none', async () => {
    const engine = new FakeEngine();
    engine.reply = { ...engine.reply, profiles: [] };
    const { el } = await setup(engine);
    expect(el().querySelector('.none')!.textContent).toContain('No profiles yet.');
    expect(el().querySelector('sc-data-grid')).toBeNull();
    expect(el().querySelector('.detail')!.textContent).toContain('Save a profile to see it here.');
  });
});
