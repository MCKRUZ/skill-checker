import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { InventorySkill, SkillMade } from '../../core/skill-inventory-models';
import { Notifier } from '../../core/notifier';
import { MadeByPanel } from './made-by-panel';
import { skill } from './skill.rig';

class FakeEngine {
  calls: [string, Record<string, unknown>][] = [];
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls = [...this.calls, [method, params]];
    return Promise.resolve({ ok: true } as T);
  }
}

function withMade(made: Partial<SkillMade>, over: Partial<InventorySkill> = {}): InventorySkill {
  return skill('ponytail', {
    made: { kind: 'made', source: '', url: '', reason: '', by_hand: false, ...made },
    ...over,
  });
}

async function setup(s: InventorySkill) {
  const engine = new FakeEngine();
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(MadeByPanel);
  fixture.componentRef.setInput('skill', s);
  let changed = 0;
  fixture.componentInstance.changed.subscribe(() => changed++);
  fixture.detectChanges();
  await fixture.whenStable();
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    await new Promise((r) => setTimeout(r));
    await fixture.whenStable();
    fixture.detectChanges();
  };
  const button = (label: string) =>
    [...el().querySelectorAll('button')].find(
      (b) => b.textContent?.trim() === label,
    ) as HTMLButtonElement;
  return { fixture, engine, el, settle, button, changed: () => changed };
}

describe('MadeByPanel', () => {
  afterEach(() => TestBed.resetTestingModule());

  it('should say who made it, how skillcheck knows, and link to where it came from', async () => {
    const r = await setup(
      withMade({
        kind: 'probably',
        source: 'dietrichgebert/ponytail',
        url: 'https://skills.sh/dietrichgebert/ponytail',
        reason: 'A matching copy is published at dietrichgebert/ponytail.',
      }),
    );
    expect(r.el().querySelector('.word')!.textContent!.trim()).toBe('Probably downloaded');
    expect(r.el().querySelector('.reason')!.textContent).toContain('A matching copy is published');
    const a = r.el().querySelector('a.source') as HTMLAnchorElement;
    expect(a.textContent!.trim()).toBe('dietrichgebert/ponytail');
    expect(a.href).toBe('https://skills.sh/dietrichgebert/ponytail');
  });

  it('should save a download set by hand, with where it came from', async () => {
    const r = await setup(withMade({ kind: 'made', reason: 'No copy found.' }));
    r.button('Change…').click();
    r.fixture.detectChanges();
    const down = r.el().querySelector('input[value="downloaded"]') as HTMLInputElement;
    down.click();
    r.fixture.detectChanges();
    const from = r.el().querySelector('input[name="made-source"]') as HTMLInputElement;
    from.value = ' dietrichgebert/ponytail ';
    from.dispatchEvent(new Event('input'));
    r.fixture.detectChanges();
    r.button('Save').click();
    await r.settle();
    expect(r.engine.calls).toEqual([
      [
        'skills.set_source',
        {
          ref: r.fixture.componentInstance.skill().ref,
          kind: 'downloaded',
          source: 'dietrichgebert/ponytail',
        },
      ],
    ]);
    expect(r.changed()).toBe(1);
    expect(r.button('Change…')).toBeTruthy();
  });

  it('should go back to the automatic answer for a label set by hand', async () => {
    const r = await setup(
      withMade({ kind: 'made', by_hand: true, reason: 'You set this yourself.' }),
    );
    r.button('Use the automatic answer').click();
    await r.settle();
    expect(r.engine.calls).toEqual([
      ['skills.set_source', { ref: r.fixture.componentInstance.skill().ref, clear: true }],
    ]);
  });

  it('should not offer a change for a plugin or skill pack skill, whose source is on record', async () => {
    const r = await setup(withMade({ kind: 'downloaded', source: 'design' }, { via: 'plugin' }));
    expect(r.button('Change…')).toBeUndefined();
  });

  it('should report a failed save and keep the form open', async () => {
    const r = await setup(withMade({ kind: 'made' }));
    r.engine.call = () => Promise.reject(new Error('engine down'));
    const said: string[] = [];
    const notifier = TestBed.inject(Notifier);
    notifier.error = (text: string) => void said.push(text);
    r.button('Change…').click();
    r.fixture.detectChanges();
    r.button('Save').click();
    await r.settle();
    expect(said).toEqual(['Could not save who made this skill']);
    expect(r.button('Save')).toBeTruthy();
    expect(r.changed()).toBe(0);
  });
});
