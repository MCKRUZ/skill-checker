import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { PackRemoved } from '../../core/pack-models';
import { FakePackEngine, PACKS } from './pack.rig';
import { PackRemovePanel } from './pack-remove-panel';

async function setup(engine = new FakePackEngine(), name = 'lean-build') {
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(PackRemovePanel);
  fixture.componentRef.setInput('repo', 'JuliusBrussee/caveman');
  fixture.componentRef.setInput('name', name);
  const finished = vi.fn();
  fixture.componentInstance.finished.subscribe(finished);
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    await new Promise((r) => setTimeout(r));
    await fixture.whenStable();
    fixture.detectChanges();
  };
  await settle();
  const boxes = () => [...el().querySelectorAll<HTMLInputElement>('input[type="checkbox"]')];
  const button = (label: string) =>
    [...el().querySelectorAll('button')].find((b) => b.textContent?.trim() === label) as
      HTMLButtonElement | undefined;
  const notify = TestBed.inject(Notifier);
  const good = vi.spyOn(notify, 'good');
  const error = vi.spyOn(notify, 'error');
  return { engine, el, settle, boxes, button, finished, good, error };
}

describe('PackRemovePanel', () => {
  afterEach(() => vi.restoreAllMocks());

  it('should list the whole pack, with the skill it was opened from ticked', async () => {
    const { el, boxes } = await setup();
    const labels = [...el().querySelectorAll('li label')].map((l) =>
      l.textContent!.replace(/\s+/g, ' ').trim(),
    );
    expect(labels).toEqual([
      'caveman ran 9 times',
      'lean-build never ran',
      'verify-and-stop ran once · Claude Code doesn’t load it',
    ]);
    expect(boxes().map((b) => b.checked)).toEqual([false, true, false]);
  });

  it('should warn in full that every AI tool loses the skills, and point to Set aside for Claude Code alone', async () => {
    const text = (await setup()).el().textContent!.replace(/\s+/g, ' ');
    expect(text).toContain('deletes them from this computer for every AI tool that uses them');
    expect(text).toContain('Set aside');
    expect(text).toContain('Put back reinstalls the latest version from GitHub');
  });

  it('should count the ticks on its button and send only the ticked names', async () => {
    const r = await setup();
    expect(r.button('Remove 1 skill')).toBeTruthy();
    r.boxes()[0].click();
    await r.settle();
    r.engine.outcome = {
      status: 'done',
      error: '',
      result: {
        change_id: 'pack_1',
        removed: ['caveman', 'lean-build'],
        left: [],
        backup: 'B',
        error: '',
      } satisfies PackRemoved,
    };
    r.button('Remove 2 skills')!.click();
    await r.settle();
    await r.settle();
    expect(r.engine.made('packs.remove')).toEqual([
      { repo: 'JuliusBrussee/caveman', names: ['caveman', 'lean-build'] },
    ]);
    expect(r.el().textContent).toContain('Removed caveman and lean-build.');
    // the removed skill's row leaves the table, closing this panel, so the outcome is also a notice
    expect(r.good).toHaveBeenCalledWith(
      'Removed caveman and lean-build.',
      'A copy is kept in B. Put back is above the Skills table.',
    );
    expect(r.error).not.toHaveBeenCalled();
    expect(r.finished).toHaveBeenCalledTimes(1);
  });

  it('should tick the whole pack when opened for the pack rather than one skill', async () => {
    const { boxes, button } = await setup(new FakePackEngine(), '');
    expect(boxes().map((b) => b.checked)).toEqual([true, true, true]);
    expect(button('Remove 3 skills')).toBeTruthy();
  });

  it('should leave out Set aside for a pack Claude Code loads none of', async () => {
    const none = {
      ...PACKS,
      packs: [
        {
          repo: 'JuliusBrussee/caveman',
          skills: [{ name: 'lean-build', copy: true, in_claude: false, runs: 0 }],
        },
      ],
    };
    const text = (await setup(new FakePackEngine(none), '')).el().textContent!;
    expect(text).toContain('for every AI tool that uses them');
    expect(text).not.toContain('Set aside');
  });

  it('should not offer to remove nothing', async () => {
    const r = await setup();
    r.boxes()[1].click();
    await r.settle();
    expect(r.button('Remove 0 skills')!.disabled).toBe(true);
  });

  it('should say plainly what the installer left behind and why it stopped', async () => {
    const r = await setup();
    r.engine.outcome = {
      status: 'done',
      error: '',
      result: {
        change_id: 'pack_1',
        removed: [],
        left: [{ name: 'lean-build', parts: ['its copy', 'the installer’s record'] }],
        backup: 'B',
        error: 'The skill installer timed out after 4 minutes.',
      } satisfies PackRemoved,
    };
    r.button('Remove 1 skill')!.click();
    await r.settle();
    await r.settle();
    const text = r.el().textContent!.replace(/\s+/g, ' ');
    expect(text).toContain(
      'lean-build is not fully removed: its copy and the installer’s record are still there.',
    );
    expect(text).toContain('The skill installer timed out after 4 minutes.');
    expect(r.error).toHaveBeenCalledWith(
      'Not everything was removed',
      'lean-build is not fully removed: its copy and the installer’s record are still there. The skill installer timed out after 4 minutes.',
    );
  });

  it('should show the engine’s refusal instead of a result', async () => {
    const r = await setup();
    r.engine.outcome = {
      status: 'error',
      error: 'Node isn’t installed, so the skill installer can’t run.',
    };
    r.button('Remove 1 skill')!.click();
    await r.settle();
    await r.settle();
    expect(r.el().querySelector('[role="alert"]')!.textContent).toContain('Node isn’t installed');
  });

  it('should explain, without a button, when Node is missing', async () => {
    const r = await setup(new FakePackEngine({ ...PACKS, installer_ready: false }));
    expect(r.el().textContent).toContain('Node isn’t installed');
    expect(r.button('Remove 1 skill')).toBeUndefined();
  });
});
