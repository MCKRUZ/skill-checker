import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { describe, expect, it } from 'vitest';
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
  await fixture.whenStable();
  fixture.detectChanges();
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    await new Promise((r) => setTimeout(r));
    await fixture.whenStable();
    fixture.detectChanges();
  };
  return { el, settle };
}

describe('ProjectsPage', () => {
  it('should group projects by recent use and say how many differ', async () => {
    const { el } = await setup();
    const head = el().querySelector('.page-head')!.textContent!.replace(/\s+/g, ' ');
    expect(head).toContain(
      'Claude Code has opened 2 projects on this computer. 1 is set up differently',
    );
    const bands = [...el().querySelectorAll('.group-head .title')].map((t) =>
      t.textContent!.trim(),
    );
    expect(bands).toEqual(['Used in the last 30 days', 'No session logs kept']);
    const rows = [...el().querySelectorAll('button.row')].map((b) => b.textContent!.trim());
    expect(rows).toEqual(['billing', 'old-site']);
  });

  it('should show the first project in the detail pane, and another when chosen', async () => {
    const { el, settle } = await setup();
    const detail = () => el().querySelector('.detail-pane')!.textContent!.replace(/\s+/g, ' ');
    expect(detail()).toContain('billing');
    expect(detail()).toContain('ledger');
    expect(detail()).toContain('tdd skill off here');
    expect(detail()).toContain('github');
    expect(detail()).toContain('billing\\CLAUDE.md');
    el().querySelectorAll<HTMLButtonElement>('button.row')[1].click();
    await settle();
    expect(detail()).toContain('old-site');
    expect(detail()).toContain('None: it loads only your skills');
  });

  it('should find projects by search and say when none match', async () => {
    const { el, settle } = await setup();
    const box = el().querySelector<HTMLInputElement>('input[type=search]')!;
    box.value = 'context7';
    box.dispatchEvent(new Event('input'));
    await settle();
    expect([...el().querySelectorAll('button.row')].map((b) => b.textContent!.trim())).toEqual([
      'billing',
    ]);
    box.value = 'zzz';
    box.dispatchEvent(new Event('input'));
    await settle();
    expect(el().querySelector('.none')!.textContent).toContain('No project matches');
  });
});
