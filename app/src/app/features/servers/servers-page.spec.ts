import { ComponentFixture, TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent, JobView } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { Server, ServerChange, ServersList } from '../../core/server-models';
import { ServersPage } from './servers-page';
import { SwitchDialog } from './switch-dialog';

const A = 'C:\\code\\alpha';

const SERVER: Server = {
  key: 'user:files',
  name: 'files',
  scope: 'user',
  plugin: null,
  project: null,
  source: 'C:\\Users\\me\\.claude.json',
  transport: 'stdio',
  command: 'npx',
  args: [],
  url: '',
  env_names: [],
  header_names: [],
  always_load: false,
  states: { [A]: 'on' },
  notes: [],
  changes: [],
};

const LIST: ServersList = {
  servers: [SERVER],
  projects: [{ path: A, name: 'alpha' }],
  everywhere: 'everywhere',
};

const CHANGE: ServerChange = {
  id: 'c1',
  section: 'mcp.off',
  name: 'files',
  file: 'C:\\Users\\me\\.claude.json',
  project: A,
  before: false,
  after: true,
  source: 'skillcheck',
  texts: [],
  at: '2026-12-15T10:00:00Z',
  undone_at: null,
  keys: [],
  batch: 'b1',
};

function job(status: JobView['status']): JobView {
  return {
    id: 'j1',
    kind: 'switch',
    title: 'Turn off files',
    subject: SERVER.key,
    status,
    started_at: '',
    finished_at: '',
    error: status === 'error' ? 'disk full' : '',
    progress: {},
  } as JobView;
}

/** Stands in for the engine: lists come back at once, events are pushed by the test. */
class FakeEngine {
  handlers: ((e: EngineEvent) => void)[] = [];
  lists = 0;

  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers = [...this.handlers, handler];
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }

  call<T>(method: string): Promise<T> {
    if (method === 'servers.list') this.lists++;
    return Promise.resolve((method === 'servers.list' ? LIST : job('running')) as T);
  }

  emit(event: string, data: Record<string, unknown>): void {
    this.handlers.forEach((h) => h({ event, data } as EngineEvent));
  }
}

interface Rig {
  readonly fixture: ComponentFixture<ServersPage>;
  readonly engine: FakeEngine;
  readonly notify: Notifier;
  /** A switch the dialog started. */
  started(view: JobView): void;
  /** Whether the page holds switching back (the head's Turn off… button says so). */
  busy(): boolean;
}

async function setup(): Promise<Rig> {
  const engine = new FakeEngine();
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(ServersPage);
  await fixture.whenStable();
  const dialog = fixture.debugElement.query(By.directive(SwitchDialog)).componentInstance;
  const turnOff = () =>
    [...(fixture.nativeElement as HTMLElement).querySelectorAll('sc-server-detail button')].find(
      (b) => b.textContent?.trim() === 'Turn off…',
    )!;
  return {
    fixture,
    engine,
    notify: TestBed.inject(Notifier),
    started: (view) => (dialog as SwitchDialog).started.emit(view),
    busy: () => {
      fixture.detectChanges();
      return turnOff().getAttribute('aria-disabled') === 'true';
    },
  };
}

describe('ServersPage', () => {
  afterEach(() => vi.restoreAllMocks());

  it('should settle a switch whose job finished before its start call replied', async () => {
    const { engine, notify, started, busy } = await setup();
    const good = vi.spyOn(notify, 'good');

    engine.emit('job.finished', { ...job('done'), job: 'j1', result: { changes: [CHANGE] } });
    started(job('running'));

    expect(busy()).toBe(false);
    expect(good).toHaveBeenCalledOnce();
  });

  it('should hold switching while a job runs and offer Undo when it is done', async () => {
    const { fixture, engine, notify, started, busy } = await setup();
    const good = vi.spyOn(notify, 'good');

    started(job('running'));
    expect(busy()).toBe(true);

    engine.emit('job.finished', { ...job('done'), job: 'j1', result: { changes: [CHANGE] } });
    expect(busy()).toBe(false);
    expect(good).toHaveBeenCalledWith('Turn off files', 'Turned off in alpha');
    expect(fixture.nativeElement.querySelector('.undo-bar').textContent).toContain(
      'files: Turned off in alpha',
    );
  });

  it('should report a failed job as an error', async () => {
    const { engine, notify, started, busy } = await setup();
    const good = vi.spyOn(notify, 'good');
    const error = vi.spyOn(notify, 'error');

    started(job('running'));
    engine.emit('job.finished', { ...job('error'), job: 'j1' });

    expect(busy()).toBe(false);
    expect(error).toHaveBeenCalledWith('Turn off files did not finish', 'disk full');
    expect(good).not.toHaveBeenCalled();
  });

  it('should read the servers again when they change', async () => {
    const { engine } = await setup();
    const before = engine.lists;

    engine.emit('servers.changed', { key: SERVER.key });

    expect(engine.lists).toBe(before + 1);
  });

  it('should stop listening to the engine when the page goes away', async () => {
    const { fixture, engine } = await setup();
    expect(engine.handlers.length).toBe(1);

    fixture.destroy();

    expect(engine.handlers.length).toBe(0);
  });
});
