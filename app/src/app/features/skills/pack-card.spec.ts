import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { PackList, PackPutBack } from '../../core/pack-models';
import { FakePackEngine, PACKS } from './pack.rig';
import { PackCard } from './pack-card';

const LOADED: PackList = {
  ...PACKS,
  packs: [
    { repo: 'mattpocock/skills', skills: [{ name: 'tdd', copy: true, in_claude: true, runs: 3 }] },
  ],
};

const UNLOADED: PackList = {
  ...PACKS,
  packs: [
    ...LOADED.packs,
    {
      repo: 'JuliusBrussee/caveman',
      skills: [
        { name: 'lean-build', copy: true, in_claude: false, runs: 0 },
        { name: 'migration', copy: true, in_claude: false, runs: 0 },
      ],
    },
  ],
};

const REMOVED: PackList = {
  ...LOADED,
  removed: [
    {
      id: 'pack_1',
      repo: 'JuliusBrussee/caveman',
      names: ['caveman', 'lean-build'],
      agents: ['codex', 'claude-code'],
      backup: 'C:\\b\\pack_1',
      at: '2026-12-17T09:30:00',
    },
  ],
};

async function setup(engine: FakePackEngine) {
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(PackCard);
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    await new Promise((r) => setTimeout(r));
    await fixture.whenStable();
    fixture.detectChanges();
  };
  await settle();
  const button = (label: string) =>
    [...el().querySelectorAll('button')].find((b) => b.textContent?.trim() === label);
  const text = () => el().textContent!.replace(/\s+/g, ' ');
  return { el, settle, button, text };
}

describe('PackCard', () => {
  it('should show nothing when every pack loads in Claude Code and nothing was removed', async () => {
    const { el } = await setup(new FakePackEngine(LOADED));
    expect(el().textContent!.trim()).toBe('');
  });

  it('should list packs Claude Code loads none of, since they never show in the table', async () => {
    const r = await setup(new FakePackEngine(UNLOADED));
    const fold = r.el().querySelector('details')!;
    expect(fold.open).toBe(false);
    expect(fold.querySelector('summary')!.textContent!.replace(/\s+/g, ' ').trim()).toBe(
      '1 skill pack Claude Code doesn’t load (2 skills)',
    );
    expect(r.text()).toContain('JuliusBrussee/caveman: 2 skills, none loaded by Claude Code');
    expect(r.text()).not.toContain('mattpocock/skills');
    r.button('Remove…')!.click();
    await r.settle();
    await r.settle();
    const panel = r.el().querySelector('sc-pack-remove-panel')!;
    expect(panel).toBeTruthy();
    const ticks = [...panel.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')];
    expect(ticks.map((b) => b.checked)).toEqual([true, true]);
  });

  it('should list each removal with what it took away', async () => {
    const r = await setup(new FakePackEngine(REMOVED));
    expect(r.text()).toContain('caveman and lean-build, from JuliusBrussee/caveman');
    expect(r.button('Put back')).toBeTruthy();
  });

  it('should put a removal back and say what came back', async () => {
    const engine = new FakePackEngine(REMOVED);
    const r = await setup(engine);
    engine.outcome = {
      status: 'done',
      error: '',
      result: { back: ['caveman'], missing: ['lean-build'], error: '' } satisfies PackPutBack,
    };
    engine.list = LOADED;
    r.button('Put back')!.click();
    await r.settle();
    await r.settle();
    expect(engine.made('packs.put_back')).toEqual([{ change_id: 'pack_1' }]);
    expect(r.text()).toContain('Put back caveman. lean-build did not come back.');
  });
});
