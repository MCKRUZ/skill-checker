import { ComponentFixture, TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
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
  test: null,
  about: [],
};

const LIST: ServersList = {
  servers: [SERVER],
  projects: [{ path: A, name: 'alpha' }],
  everywhere: 'everywhere',
  summaries: false,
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
  testReply: unknown = null;
  list: ServersList = LIST;
  tests: Record<string, unknown>[] = [];

  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers = [...this.handlers, handler];
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }

  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    if (method === 'servers.list') this.lists++;
    if (method === 'servers.test') {
      this.tests = [...this.tests, params];
      return Promise.resolve(this.testReply as T);
    }
    return Promise.resolve((method === 'servers.list' ? this.list : job('running')) as T);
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
  /** Clicks the detail's Test connection button and lets the reply land. */
  clickTest(): Promise<void>;
  text(): string;
}

async function setup(list: ServersList = LIST): Promise<Rig> {
  const engine = new FakeEngine();
  engine.list = list;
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
    clickTest: async () => {
      const test = [
        ...(fixture.nativeElement as HTMLElement).querySelectorAll('sc-server-detail button'),
      ].find((b) => b.textContent?.trim() === 'Test connection') as HTMLButtonElement;
      test.click();
      await new Promise((r) => setTimeout(r));
      await fixture.whenStable();
    },
    text: () => {
      fixture.detectChanges();
      return (fixture.nativeElement as HTMLElement).textContent ?? '';
    },
    busy: () => {
      fixture.detectChanges();
      return turnOff().getAttribute('aria-disabled') === 'true';
    },
  };
}

describe('ServersPage', () => {
  beforeAll(() => {
    // jsdom has no modal dialogs; these behave like the browser's for what the dialogs rely on.
    HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function (this: HTMLDialogElement) {
      if (!this.open) return;
      this.open = false;
      this.dispatchEvent(new Event('close'));
    };
  });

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

  it('should show a running connection test on its server and report how it went', async () => {
    const { engine, notify, clickTest, text, busy } = await setup();
    const good = vi.spyOn(notify, 'good');
    engine.testReply = { ...job('running'), id: 'p1', kind: 'probe' };

    await clickTest();
    expect(text()).toContain('Testing…');
    expect(busy()).toBe(false);

    const result = { status: 'ok', tools: [{ name: 'read', description: '' }], loaded: 1234 };
    engine.emit('job.finished', { ...job('done'), id: 'p1', job: 'p1', result });

    expect(text()).not.toContain('Testing…');
    expect(good).toHaveBeenCalledWith('files works', '1 tool, ~1.2k tokens at start');
  });

  it('should ask before testing an unapproved server, then test with the confirmation', async () => {
    const { fixture, engine, clickTest } = await setup();
    engine.testReply = { needs_confirm: true, runs: 'npx files-mcp', reason: 'Not approved.' };

    await clickTest();
    const dialog = (fixture.nativeElement as HTMLElement).querySelector('sc-run-confirm-dialog')!;
    expect(dialog.textContent).toContain('npx files-mcp');

    engine.testReply = { ...job('running'), id: 'p2' };
    const run = [...dialog.querySelectorAll('button')].find(
      (b) => b.textContent?.trim() === 'Run it',
    )!;
    run.click();
    await fixture.whenStable();

    expect(engine.tests).toEqual([{ key: SERVER.key }, { key: SERVER.key, confirmed: true }]);
  });

  it('should start one test when Test connection is clicked twice before the engine replies', async () => {
    const { fixture, engine, text } = await setup();
    engine.testReply = { ...job('running'), id: 'p3', kind: 'probe' };
    const test = [
      ...(fixture.nativeElement as HTMLElement).querySelectorAll('sc-server-detail button'),
    ].find((b) => b.textContent?.trim() === 'Test connection') as HTMLButtonElement;

    test.click();
    test.click();
    expect(text()).toContain('Testing…');
    await new Promise((r) => setTimeout(r));
    await fixture.whenStable();

    expect(engine.tests).toEqual([{ key: SERVER.key }]);
    expect(text()).toContain('Testing…');
  });

  describe('what a server does', () => {
    const DESCRIBED: Server = {
      ...SERVER,
      about: [
        { source: 'npm', text: 'Docs for any library', name: 'docs-mcp' },
        { source: 'plugin', text: 'Library tools', name: 'libs', shared: 3 },
      ],
      test: {
        status: 'ok',
        latency_ms: 50,
        error: '',
        server_name: 'files',
        server_version: '1',
        protocol_version: '2025-06-18',
        tools: [],
        at_start: 100,
        all_tools: 900,
        loaded: 100,
        at: '2026-12-15T10:00:00Z',
      },
    };

    function page(rig: Rig): HTMLElement {
      rig.fixture.detectChanges();
      return rig.fixture.nativeElement as HTMLElement;
    }

    it('should describe each server under its name, best description first', async () => {
      const rig = await setup({ ...LIST, servers: [DESCRIBED] });
      expect(page(rig).querySelector('tbody .about')?.textContent?.trim()).toBe('Docs for any library');
    });

    it('should list every description in the detail pane with where it came from', async () => {
      const rig = await setup({ ...LIST, servers: [DESCRIBED] });
      const about = page(rig).querySelector('sc-server-detail .about')!.textContent!.replace(/\s+/g, ' ');
      expect(about).toContain('Docs for any library From its npm page, docs-mcp');
      expect(about).toContain('Library tools The libs plugin’s description, shared by its 3 servers');
    });

    it('should say how to get Claude’s summary while Use LLM analysis is off', async () => {
      const rig = await setup({ ...LIST, servers: [DESCRIBED] });
      expect(page(rig).querySelector('sc-server-detail .about')?.textContent).toContain(
        'turn on Use LLM analysis in Settings',
      );
    });

    it('should say so when nothing describes a server yet', async () => {
      const rig = await setup();
      expect(page(rig).querySelector('tbody .about')).toBeNull();
      expect(page(rig).querySelector('sc-server-detail .about')?.textContent).toContain(
        'Nothing describes it yet',
      );
    });
  });

  describe('a server set up in more than one place', () => {
    const LOCAL: Server = {
      ...SERVER,
      key: `local:${A}:files`,
      scope: 'local',
      project: A,
      states: { [A]: 'on' },
    };
    const TWO: ServersList = { ...LIST, servers: [{ ...SERVER, states: { [A]: 'shadowed' } }, LOCAL] };

    function detailTag(rig: Rig): string {
      rig.fixture.detectChanges();
      const el = rig.fixture.nativeElement as HTMLElement;
      return el.querySelector('sc-server-detail .tags .tag')?.textContent?.trim() ?? '';
    }

    function radios(rig: Rig): HTMLInputElement[] {
      rig.fixture.detectChanges();
      return [...(rig.fixture.nativeElement as HTMLElement).querySelectorAll<HTMLInputElement>(
        'sc-server-detail input[type="radio"]',
      )];
    }

    it('should show it on one row and count it once in the heading', async () => {
      const rig = await setup(TWO);
      rig.fixture.detectChanges();
      const rows = (rig.fixture.nativeElement as HTMLElement).querySelectorAll('tbody tr');
      expect(rows.length).toBe(1);
      expect(rig.text()).toContain('Set up in 2 places');
      expect(rig.text()).toMatch(/1\s+server\s+across 1\s+project;/);
    });

    it('should switch the detail pane between its copies', async () => {
      const rig = await setup(TWO);
      expect(detailTag(rig)).toBe('Just for alpha, on this PC');
      expect(radios(rig).map((r) => r.checked)).toEqual([true, false]);
      radios(rig)[1].click();
      expect(detailTag(rig)).toBe('Yours, for every project');
    });

    it('should keep the chosen copy when the servers are read again', async () => {
      const rig = await setup(TWO);
      radios(rig)[1].click();
      rig.engine.emit('servers.changed', { key: SERVER.key });
      await rig.fixture.whenStable();
      expect(detailTag(rig)).toBe('Yours, for every project');
    });
  });

  describe('by project', () => {
    const B = 'C:\\code\\beta';
    const LOCAL: Server = {
      ...SERVER,
      key: `local:${A}:files`,
      scope: 'local',
      project: A,
      states: { [A]: 'on' },
    };
    const TWO: ServersList = {
      servers: [{ ...SERVER, states: { [A]: 'shadowed', [B]: 'on' } }, LOCAL],
      projects: [
        { path: A, name: 'alpha' },
        { path: B, name: 'beta' },
      ],
      everywhere: 'everywhere',
      summaries: false,
    };

    function el(rig: Rig): HTMLElement {
      rig.fixture.detectChanges();
      return rig.fixture.nativeElement as HTMLElement;
    }

    function button(rig: Rig, scope: string, text: string): HTMLButtonElement {
      return [...el(rig).querySelectorAll<HTMLButtonElement>(`${scope} button`)].find(
        (b) => b.textContent?.trim() === text,
      )!;
    }

    async function byProject(): Promise<Rig> {
      const rig = await setup(TWO);
      button(rig, '.views', 'By project').click();
      return rig;
    }

    it('should describe each server by the copy that runs in the chosen project', async () => {
      const rig = await setup({
        ...TWO,
        servers: [
          { ...TWO.servers[0], about: [{ source: 'server', text: 'Your copy' }] },
          { ...LOCAL, about: [{ source: 'server', text: 'This project’s copy' }] },
        ],
      });
      button(rig, '.views', 'By project').click();
      expect(el(rig).querySelector('sc-project-detail .about')?.textContent?.trim()).toBe('This project’s copy');
    });

    it('should list one row per project', async () => {
      const rig = await byProject();
      const rows = [...el(rig).querySelectorAll('tbody tr')].map((r) => r.querySelector('.row')?.textContent);
      expect(rows).toEqual(['alpha', 'beta']);
    });

    it('should switch a server in the chosen project only, never everywhere', async () => {
      const rig = await byProject();
      const dialog = rig.fixture.debugElement.query(By.directive(SwitchDialog)).componentInstance as SwitchDialog;
      const open = vi.spyOn(dialog, 'open').mockImplementation(() => undefined);
      button(rig, 'sc-project-detail', 'Turn off…').click();
      expect(open).toHaveBeenCalledTimes(1);
      expect(open.mock.calls[0][0].scope).toBe(A);
      expect(open.mock.calls[0][0].server.key).toBe(LOCAL.key);
    });

    it('should test the copy that runs in the chosen project', async () => {
      const rig = await byProject();
      rig.engine.testReply = job('running');
      button(rig, 'sc-project-detail', 'Test connection').click();
      await rig.fixture.whenStable();
      expect(rig.engine.tests.map((t) => t['key'])).toEqual([LOCAL.key]);
    });
  });

  describe('by status', () => {
    const RUNS: Server = { ...SERVER, key: 'user:aaa', name: 'aaa', states: { [A]: 'on' } };
    const OFF: Server = { ...SERVER, key: 'user:bbb', name: 'bbb', states: { [A]: 'off' } };
    const WAITS: Server = {
      ...SERVER,
      key: `project:${A}:zzz`,
      name: 'zzz',
      scope: 'project',
      project: A,
      states: { [A]: 'pending' },
    };
    const MIXED: ServersList = {
      servers: [RUNS, OFF, WAITS],
      projects: [{ path: A, name: 'alpha' }],
      everywhere: 'everywhere',
      summaries: false,
    };

    function el(rig: Rig): HTMLElement {
      rig.fixture.detectChanges();
      return rig.fixture.nativeElement as HTMLElement;
    }

    async function byStatus(list: ServersList = MIXED): Promise<Rig> {
      const rig = await setup(list);
      [...el(rig).querySelectorAll<HTMLButtonElement>('.views button')]
        .find((b) => b.textContent?.trim() === 'By status')!
        .click();
      return rig;
    }

    /** Headings and server names, top to bottom. */
    function lines(rig: Rig): string[] {
      return [...el(rig).querySelectorAll('.group-head .title, tbody .row')].map((e) => e.textContent!.trim());
    }

    it('should put each server under Needs you, Running or Not running, in that order', async () => {
      const rig = await byStatus();
      expect(lines(rig)).toEqual(['Needs you', 'zzz', 'Running', 'aaa', 'Not running', 'bbb']);
    });

    it('should leave out a heading with no servers under it', async () => {
      const rig = await byStatus({ ...MIXED, servers: [RUNS] });
      expect(lines(rig)).toEqual(['Running', 'aaa']);
    });

    it('should move the selection down through the headings in the order shown', async () => {
      const rig = await byStatus();
      const first = el(rig).querySelector<HTMLButtonElement>('tbody .row[aria-current="true"]')!;
      expect(first.textContent?.trim()).toBe('zzz');
      first.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
      expect(el(rig).querySelector('tbody .row[aria-current="true"]')?.textContent?.trim()).toBe('aaa');
    });
  });
});
