import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { ProjectList } from '../../core/project-models';
import { ProjectsPage } from './projects-page';
import { project } from './project-words.spec';

const recent = new Date(Date.now() - 3_600_000).toISOString();

const LIST: ProjectList = {
  projects: [
    project('billing', {
      last_used: recent,
      skills: ['ledger'],
      skills_off: ['tdd'],
      skills_on: ['demo-video'],
      servers_on: ['github', 'context7'],
      memory: ['C:\\repos\\billing\\CLAUDE.md'],
    }),
    project('old-site', { last_used: null }),
  ],
  user_memory: ['C:\\Users\\u\\.claude\\CLAUDE.md'],
};

class FakeEngine {
  on(_handler: (e: EngineEvent) => void): () => void {
    return () => undefined;
  }
  call<T>(method: string): Promise<T> {
    if (method === 'projects.list') return Promise.resolve(LIST as T);
    if (method === 'skills.list') return Promise.resolve([] as T);
    return Promise.resolve(null as T);
  }
}

async function setup() {
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: new FakeEngine() }],
  });
  const fixture = TestBed.createComponent(ProjectsPage);
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await new Promise((r) => setTimeout(r));
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  const names = () => [...el().querySelectorAll('button.row')].map((b) => b.textContent!.trim());
  const heading = () => el().querySelector('.detail h2')?.textContent!.trim();
  const button = (text: string) =>
    [...el().querySelectorAll<HTMLButtonElement>('button')].find(
      (b) => b.textContent!.trim() === text,
    );
  await settle();
  return { el, settle, names, heading, button };
}

describe('ProjectsPage', () => {
  afterEach(() => localStorage.clear());

  it('should group projects by recent use and say how many differ', async () => {
    const { el, names } = await setup();
    const head = el().querySelector('.page-head')!.textContent!.replace(/\s+/g, ' ');
    expect(head).toContain(
      'Claude Code has opened 2 projects on this computer. 1 is set up differently',
    );
    const bands = [...el().querySelectorAll('.group-head .title')].map((t) =>
      t.textContent!.trim(),
    );
    expect(bands).toEqual(['Used in the last 30 days', 'No session logs kept']);
    expect([...el().querySelectorAll('tbody')].map((b) => b.getAttribute('data-tone'))).toEqual([
      'green',
      null,
    ]);
    expect(names()).toEqual(['billing', 'old-site']);
    expect(el().querySelector('.loads')!.textContent).toContain('1 own skill · 2 MCP servers');
  });

  it('should show the first project in the detail pane, and another when chosen', async () => {
    const { el, settle } = await setup();
    const detail = () => el().querySelector('.detail-pane')!.textContent!.replace(/\s+/g, ' ');
    expect(detail()).toContain('billing');
    expect(detail()).toContain('ledger');
    expect(detail()).toContain('tdd skill off here');
    expect(detail()).toContain('demo-video skill on here');
    expect(detail()).toContain('tdd skill off here');
    expect(detail()).toContain('github');
    expect(detail()).toContain('billing\\CLAUDE.md');
    el().querySelectorAll<HTMLButtonElement>('button.row')[1].click();
    await settle();
    expect(detail()).toContain('old-site');
    expect(detail()).toContain('None: it loads only your skills');
  });

  it('should find projects by search and say when none match', async () => {
    const { el, settle, button, names } = await setup();
    const box = el().querySelector<HTMLInputElement>('input.search')!;
    box.value = 'context7';
    box.dispatchEvent(new Event('input'));
    await settle();
    expect(names()).toEqual(['billing']);
    box.value = 'zzz';
    box.dispatchEvent(new Event('input'));
    await settle();
    expect(el().querySelector('.none')!.textContent).toContain('No project matches “zzz”.');
    expect(el().querySelector('.detail')).toBeNull();
    button('Clear search')!.click();
    await settle();
    expect(names()).toEqual(['billing', 'old-site']);
  });

  it('should sort by every column, either way', async () => {
    const { el, settle, names } = await setup();
    const heads = [...el().querySelectorAll<HTMLButtonElement>('thead button.sort')];
    expect(heads.map((b) => b.textContent!.trim())).toEqual([
      'Project',
      'Last used',
      'Differs here',
    ]);
    expect(el().querySelectorAll('thead th[aria-sort]').length).toBe(3);
    const group = el().querySelector<HTMLSelectElement>('.bar select')!;
    group.value = 'none';
    group.dispatchEvent(new Event('change'));
    await settle();
    heads[0].click();
    await settle();
    expect(names()).toEqual(['billing', 'old-site']);
    heads[0].click();
    await settle();
    expect(names()).toEqual(['old-site', 'billing']);
    heads[2].click();
    await settle();
    expect(names()).toEqual(['billing', 'old-site']);
  });

  it('should move the selection and the focus with the arrow keys', async () => {
    const { el, settle, heading } = await setup();
    expect(heading()).toBe('billing');
    el()
      .querySelector('button.row[aria-current="true"]')!
      .dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    await settle();
    expect(heading()).toBe('old-site');
    expect(document.activeElement?.textContent?.trim()).toBe('old-site');
  });

  it('should keep the chosen project open when a sort puts another first', async () => {
    const { el, settle, names, heading } = await setup();
    el().querySelectorAll<HTMLButtonElement>('button.row')[1].click();
    await settle();
    el().querySelectorAll<HTMLButtonElement>('button.row')[0].click();
    await settle();
    const group = el().querySelector<HTMLSelectElement>('.bar select')!;
    group.value = 'none';
    group.dispatchEvent(new Event('change'));
    await settle();
    const byName = el().querySelector<HTMLButtonElement>('thead button.sort')!;
    byName.click();
    await settle();
    byName.click();
    await settle();
    expect(names()).toEqual(['old-site', 'billing']);
    expect(heading()).toBe('billing');
  });
});
