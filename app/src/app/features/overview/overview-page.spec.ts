import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { hook, hookList } from '../hooks/hook-words.spec';
import { memory } from '../memory/memory-words.spec';
import { part } from '../parts/part-words.spec';
import { permissionList } from '../permissions/permission-words.spec';
import { project } from '../projects/project-words.spec';
import { skill } from '../skills/skill-words.spec';
import { OverviewPage } from './overview-page';
import { plugin, row, server, servers, setupView } from './overview-words.spec';

class FakeEngine {
  private readonly handlers: ((e: EngineEvent) => void)[] = [];
  readonly asked: string[] = [];
  /** Ends the setup.view answers held back while `slow`. */
  readonly pending: (() => void)[] = [];
  slow = false;

  constructor(private readonly broken = '') {}
  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers.push(handler);
    return () => undefined;
  }
  emit(event: string, data: Record<string, unknown>): void {
    this.handlers.forEach((h) => h({ event, data } as EngineEvent));
  }
  call<T>(method: string, _params?: unknown): Promise<T> {
    this.asked.push(method);
    if (this.slow && method === 'setup.view')
      return new Promise((r) => this.pending.push(() => r(setupView() as T)));
    if (method === this.broken) return Promise.reject(new Error('the engine stopped'));
    const replies: Record<string, unknown> = {
      'skills.list': [row('a', 'needs_review'), row('b', 'approved')],
      'skills.inventory': {
        skills: [skill('a'), skill('b', { board_id: null })],
        folder: '',
        projects: 1,
      },
      'plugins.list': [plugin('a@m')],
      'servers.list': servers([server('a')]),
      'hooks.list': hookList({ hooks: [hook()] }),
      'memory.list': { items: [memory()], aside: [], folder: '' },
      'permissions.list': permissionList(),
      'projects.list': { projects: [project('a', { last_used: null })], user_memory: [] },
      'setup.view': setupView(),
      'parts.list': {
        items: [part('planner'), part('', { problems: ['It has no name'] })],
        aside: [],
        folder: '',
      },
    };
    return Promise.resolve((replies[method] ?? null) as T);
  }
}

async function setup(broken = '') {
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: new FakeEngine(broken) }],
  });
  const fixture = TestBed.createComponent(OverviewPage);
  await fixture.whenStable();
  await new Promise((r) => setTimeout(r));
  await fixture.whenStable();
  fixture.detectChanges();
  const el = fixture.nativeElement as HTMLElement;
  const tile = (area: string) =>
    el.querySelector(`[data-area="${area}"]`)!.textContent!.replace(/\s+/g, ' ').trim();
  return { el, tile };
}

describe('OverviewPage while the app opens', () => {
  it('should finish filling before it reads everything again, and then read once', async () => {
    const engine = new FakeEngine();
    engine.slow = true;
    TestBed.configureTestingModule({
      providers: [provideRouter([]), { provide: Engine, useValue: engine }],
    });
    const fixture = TestBed.createComponent(OverviewPage);
    const settle = async () => {
      fixture.detectChanges();
      await new Promise((r) => setTimeout(r));
      fixture.detectChanges();
    };
    const asked = (method: string) => engine.asked.filter((m) => m === method).length;
    await settle();
    engine.emit('job.finished', { job: 'j1', kind: 'usage-scan', subject: 'usage' });
    await settle();
    engine.emit('job.finished', { job: 'j2', kind: 'token-scan', subject: 'tokens' });
    await settle();
    expect([asked('setup.view'), asked('hooks.list')]).toEqual([1, 1]);
    engine.pending[0]();
    await settle();
    await settle();
    expect([asked('setup.view'), asked('hooks.list')]).toEqual([2, 2]);
  });
});

describe('OverviewPage', () => {
  it('should show one card per area, each linking to its page', async () => {
    const { el } = await setup();
    const links = [...el.querySelectorAll('.tile a')].map((a) => a.getAttribute('href'));
    expect(links).toEqual([
      '/setup',
      '/skills',
      '/workflow',
      '/agents',
      '/commands',
      '/hooks',
      '/memory',
      '/permissions',
      '/plugins',
      '/servers',
      '/projects',
    ]);
  });

  it('should mark what wants a look and count it in the header', async () => {
    const { el, tile } = await setup();
    expect(tile('skills')).toContain('1 isn’t on the Workflow board yet');
    expect(tile('board')).toContain('1 needs your review');
    expect(tile('agents')).toContain('1 agent');
    expect(tile('agents')).toContain('1 has a problem');
    expect(tile('setup')).toContain('1 check wants a look');
    expect(tile('setup')).toContain('Hooks that slow every step: 2 slow hook(s)');
    // the setup, skills, board, agents and commands cards each have one line that wants a look
    expect(el.querySelectorAll('.lines .look').length).toBe(5);
    expect(el.querySelector('.page-head')!.textContent).toContain('5 things want a look.');
  });

  it('should still show the other cards when one area cannot be read', async () => {
    const { tile } = await setup('plugins.list');
    expect(tile('plugins')).toContain('Couldn’t read this: the engine stopped');
    expect(tile('servers')).toContain('1 MCP server');
  });
});
