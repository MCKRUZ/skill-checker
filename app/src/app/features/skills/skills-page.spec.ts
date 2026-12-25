import { ComponentFixture, TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { InventorySkill, SkillInventory } from '../../core/skill-inventory-models';
import { SkillsPage } from './skills-page';
import { skill } from './skill-words.spec';

const MINE = skill('alpha', {
  install: { id: 'inst1', installed_at: '2026-12-15T09:00:00', verdict: 'PASS' },
  verdict: 'PASS',
});
const OFF = skill('beta', { switch: { state: 'some', off_in: ['web'], on_in: [], user_in: [] } });
const NEW = skill('gamma', {
  board_id: null,
  switch: { state: 'on', off_in: [], on_in: [], user_in: [] },
});
const PROJECT = skill('delta', {
  applies: 'project',
  via: 'project',
  project: 'C:\\R\\Billing\\src',
  project_name: 'Billing\\src',
});

const LIST: SkillInventory = {
  skills: [NEW, OFF, PROJECT, MINE],
  folder: 'C:\\Users\\u\\.claude\\skills',
  projects: 9,
  listing: null,
};

/** Stands in for the engine: replies come back at once and every call is recorded. */
class FakeEngine {
  constructor(private readonly list: SkillInventory = LIST) {}
  calls: [string, Record<string, unknown>][] = [];
  private handlers: ((e: EngineEvent) => void)[] = [];
  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers = [...this.handlers, handler];
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }
  emit(event: string, data: Record<string, unknown>): void {
    this.handlers.forEach((h) => h({ event, data } as EngineEvent));
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls = [...this.calls, [method, params]];
    if (method === 'skills.inventory') return Promise.resolve(this.list as T);
    if (method === 'skills.list') return Promise.resolve([] as T);
    if (method === 'packs.list')
      return Promise.resolve({ installer_ready: true, installer: '', packs: [], removed: [] } as T);
    return Promise.resolve(null as T);
  }
  made(method: string): Record<string, unknown>[] {
    return this.calls.filter(([m]) => m === method).map(([, p]) => p);
  }
}

interface Rig {
  readonly fixture: ComponentFixture<SkillsPage>;
  readonly engine: FakeEngine;
  el(): HTMLElement;
  rows(): string[];
  selected(): string;
  button(label: string, within?: string): HTMLButtonElement;
  settle(): Promise<void>;
}

async function setup(list: SkillInventory = LIST): Promise<Rig> {
  const engine = new FakeEngine(list);
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: engine }],
  });
  const fixture = TestBed.createComponent(SkillsPage);
  await fixture.whenStable();
  fixture.detectChanges();
  const el = () => fixture.nativeElement as HTMLElement;
  return {
    fixture,
    engine,
    el,
    rows: () => [...el().querySelectorAll('button.row')].map((b) => b.textContent!.trim()),
    selected: () => el().querySelector('button.row[aria-current="true"]')!.textContent!.trim(),
    button: (label, within = '') =>
      [...el().querySelectorAll(`${within} button, ${within} a.btn`)].find(
        (b) => b.textContent?.trim() === label,
      ) as HTMLButtonElement,
    settle: async () => {
      await new Promise((r) => setTimeout(r));
      await fixture.whenStable();
      fixture.detectChanges();
    },
  };
}

describe('SkillsPage', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it('should group the skills by where they come from, project skills under their project', async () => {
    const { el, rows } = await setup();
    const bands = [...el().querySelectorAll('.group-head .title')].map((t) =>
      t.textContent!.trim(),
    );
    expect(bands).toEqual(['Personal skills', 'Project skills']);
    expect(el().querySelector('.sub-head')!.textContent).toContain('Billing\\src');
    expect(rows()).toEqual(['alpha', 'beta', 'gamma', 'delta']);
  });

  it('should sum up what loads and what is off, and offer to import the skills the board lacks', async () => {
    const { el } = await setup();
    const head = el().querySelector('.page-head')!.textContent!.replace(/\s+/g, ' ');
    expect(head).toContain(
      'Claude Code loads 4 skills on this computer; 1 is switched off somewhere.',
    );
    expect(head).toContain('1 isn’t on the Workflow board yet');
  });

  it('should show the runs of a skill that isn’t on the board', async () => {
    const ran = {
      ...NEW,
      usage: {
        uses: 3,
        uses_30d: 1,
        uses_60d: 2,
        uses_90d: 3,
        by_claude: 3,
        by_command: 0,
        last_used: '2026-12-10T10:00:00Z',
        projects: [],
      },
    };
    const { el, settle } = await setup({ ...LIST, skills: [ran] });
    await settle();
    const pane = el().querySelector('sc-inventory-detail')!.textContent!.replace(/\s+/g, ' ');
    expect(pane).toContain('Used 3 times');
    expect(pane).not.toContain('Counted once');
    expect(el().querySelector('.page-head')!.textContent).not.toContain('run count');
  });

  it('should say plainly when no skill is switched off', async () => {
    const { el } = await setup({ ...LIST, skills: [MINE, NEW] });
    const head = el().querySelector('.page-head')!.textContent!.replace(/\s+/g, ' ');
    expect(head).toContain(
      'Claude Code loads 2 skills on this computer; none is switched off anywhere.',
    );
  });

  it('should open the first skill, then the one chosen, by click or arrow key', async () => {
    const { el, selected, settle, engine } = await setup();
    expect(selected()).toBe('alpha');
    expect(engine.made('skills.get')).toEqual([{ skill_id: 'id-alpha' }]);
    (el().querySelector('button.row[data-ref$="#gamma"]') as HTMLButtonElement).click();
    await settle();
    expect(selected()).toBe('gamma');
    expect(el().querySelector('sc-inventory-detail h2')!.textContent).toBe('gamma');
    el()
      .querySelector('button.row[aria-current="true"]')!
      .dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    await settle();
    expect(selected()).toBe('delta');
    expect(document.activeElement?.textContent?.trim()).toBe('delta');
  });

  it('should import every Claude Code skill when one is not on the board', async () => {
    const rig = await setup();
    (rig.el().querySelector('button.row[data-ref$="#gamma"]') as HTMLButtonElement).click();
    await rig.settle();
    rig.button('Import to the board', 'sc-inventory-detail').click();
    await rig.settle();
    expect(rig.engine.made('skills.import')).toEqual([{ source: 'claude-code', refresh: false }]);
  });

  it('should uninstall a skill skillcheck installed only after asking', async () => {
    const rig = await setup();
    const ask = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    rig.button('Uninstall', 'sc-inventory-detail').click();
    await rig.settle();
    expect(rig.engine.made('installs.uninstall')).toEqual([]);
    rig.button('Uninstall', 'sc-inventory-detail').click();
    await rig.settle();
    expect(ask).toHaveBeenCalledTimes(2);
    expect(rig.engine.made('installs.uninstall')).toEqual([{ install_id: 'inst1' }]);
  });

  it('should search names, projects and descriptions, and say when nothing matches', async () => {
    const { fixture, rows, el } = await setup();
    const search = el().querySelector('input[type="search"]') as HTMLInputElement;
    const type = (text: string) => {
      search.value = text;
      search.dispatchEvent(new Event('input'));
      fixture.detectChanges();
    };
    type('billing');
    expect(rows()).toEqual(['delta']);
    type('nothing like it');
    expect(el().textContent).toContain('No skill matches.');
  });

  it('should keep the selection when the list is read again', async () => {
    const { el, selected, settle, fixture } = await setup();
    (el().querySelector('button.row[data-ref$="#beta"]') as HTMLButtonElement).click();
    await settle();
    const before: InventorySkill[] = [...LIST.skills];
    fixture.componentInstance['list'].set({ ...LIST, skills: [...before].reverse() });
    fixture.detectChanges();
    expect(selected()).toBe('beta');
  });

  it('should sort the rows by any column header, and the other way on the next click', async () => {
    const { el, rows, button, fixture } = await setup({
      ...LIST,
      skills: [skill('a', { tokens: 5 }), skill('b', { tokens: 50 }), skill('c', { tokens: 20 })],
    });
    const sortOf = (label: string) =>
      button(label, 'thead').closest('th')!.getAttribute('aria-sort');
    expect(rows()).toEqual(['a', 'b', 'c']);
    expect(sortOf('Skill')).toBe('ascending');
    expect(sortOf('Context')).toBe('none');
    button('Context', 'thead').click();
    fixture.detectChanges();
    expect(rows()).toEqual(['b', 'c', 'a']);
    expect(sortOf('Context')).toBe('descending');
    expect(sortOf('Skill')).toBe('none');
    button('Context', 'thead').click();
    fixture.detectChanges();
    expect(rows()).toEqual(['a', 'c', 'b']);
    expect(sortOf('Context')).toBe('ascending');
    for (const label of [
      'Skill',
      'On',
      'Made by',
      'Check',
      '30-day runs',
      '60-day runs',
      '90-day runs',
      'All-time runs',
      'Last used',
      'Context',
      'Claude sees',
    ])
      expect(button(label, 'thead'), `${label} can be sorted`).toBeTruthy();
    expect(el().querySelectorAll('thead th[aria-sort]').length).toBe(11);
  });

  it('should offer to remove a pack skill, and only a pack skill', async () => {
    const PACKED = skill('caveman', { via: 'pack', repo: 'JuliusBrussee/caveman' });
    const { el, rows, button, settle, fixture } = await setup({ ...LIST, skills: [PACKED, MINE] });
    const open = (name: string) => {
      const row = [...el().querySelectorAll<HTMLButtonElement>('button.row')].find(
        (b) => b.textContent!.trim() === name,
      )!;
      row.click();
      fixture.detectChanges();
    };
    expect(rows()).toEqual(['alpha', 'caveman']);
    expect(button('Remove pack skills…')).toBeUndefined();
    open('caveman');
    button('Remove pack skills…').click();
    await settle();
    expect(el().querySelector('sc-pack-remove-panel')).toBeTruthy();
    open('alpha');
    expect(el().querySelector('sc-pack-remove-panel')).toBeNull();
    expect(button('Remove pack skills…')).toBeUndefined();
  });

  it('should show who made each skill, and where a download came from', async () => {
    const GOT = skill('humanizer', {
      made: { kind: 'downloaded', source: 'blader/humanizer', url: '', reason: '', by_hand: false },
    });
    const { el } = await setup({ ...LIST, skills: [GOT, MINE] });
    const cells = [...el().querySelectorAll('.made-cell')].map((c) =>
      [...c.children].map((part) => part.textContent!.trim()),
    );
    expect(cells).toEqual([['Made by you'], ['Downloaded', 'blader/humanizer']]);
    const head = el().querySelector('.page-head')!.textContent!.replace(/\s+/g, ' ');
    expect(head).toContain('Who made them: 1 made by you, 1 downloaded.');
  });

  it('should look up skills not checked yet once, and check all again on request', async () => {
    const OPEN = skill('ponytail', {
      made: { kind: 'unchecked', source: '', url: '', reason: '', by_hand: false },
    });
    const rig = await setup({ ...LIST, skills: [OPEN, MINE] });
    await rig.settle();
    expect(rig.engine.made('skills.check_sources')).toEqual([{ again: false }]);
    const head = rig.el().querySelector('.page-head')!.textContent!.replace(/\s+/g, ' ');
    expect(head).toContain(
      'Checking 1 skill name against the public skills directory (names only)',
    );
  });

  it('should say when GitHub lets the lookup go on, after its hourly limit stops it', async () => {
    const OPEN = skill('ponytail', {
      made: { kind: 'unchecked', source: '', url: '', reason: '', by_hand: false },
    });
    const rig = await setup({ ...LIST, skills: [OPEN, MINE] });
    await rig.settle();
    const until = '2026-12-17T15:42:00+00:00';
    rig.engine.emit('job.finished', {
      kind: 'skill-sources',
      result: { checked: 0, left: 1, wait_until: until },
    });
    await rig.settle();
    const at = new Date(until).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
    const head = rig.el().querySelector('.page-head')!.textContent!.replace(/\s+/g, ' ');
    expect(head).toContain(`1 not checked yet. GitHub allows more lookups after ${at}.`);
  });

  it('should not look anything up when every skill is already known', async () => {
    const rig = await setup();
    await rig.settle();
    expect(rig.engine.made('skills.check_sources')).toEqual([]);
    rig.button('Check again').click();
    await rig.settle();
    expect(rig.engine.made('skills.check_sources')).toEqual([{ again: true }]);
  });

  const SEEN = {
    seen_at: '2026-12-20T05:00:00Z',
    project_name: 'jarvis',
    tokens: 7580,
    skills: 140,
    full: 14,
    cut: 0,
    name_only: 126,
    connector: 0,
  };
  const head = async (listing: SkillInventory['listing']) => {
    const rig = await setup({ ...LIST, listing });
    await rig.settle();
    return rig.el().querySelector('.page-head')!.textContent!.replace(/\s+/g, ' ');
  };

  it('should say when the list Claude picks from is too full to describe every skill', async () => {
    const shown = await head(SEEN);
    expect(shown).toContain('It fits ~7.6k tokens. In a recent chat (jarvis');
    expect(shown).toContain('Claude was shown 140 skills: 126 by name only.');
  });

  it('should say nothing when every description fitted', async () => {
    expect(await head({ ...SEEN, full: 140, name_only: 0 })).not.toContain('picks from');
  });

  it('should say nothing when no chat has a list', async () => {
    expect(await head(null)).not.toContain('picks from');
  });
});
