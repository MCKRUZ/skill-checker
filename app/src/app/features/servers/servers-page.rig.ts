/** The servers page specs' shared rig: sample servers, a fake engine and the page set up around them. */
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { ClaudeModels } from '../../core/claude-model-models';
import { Engine } from '../../core/engine';
import { claudeModels } from '../../shared/claude-models.testing';
import { EngineEvent, JobView } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { Server, ServerChange, ServersList } from '../../core/server-models';
import { ServersPage } from './servers-page';
import { SwitchDialog } from './switch-dialog';

export const A = 'C:\\code\\alpha';

export const SERVER: Server = {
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
  left: false,
  states: { [A]: 'on' },
  notes: [],
  changes: [],
  test: null,
  about: [],
};

export const LIST: ServersList = {
  servers: [SERVER],
  projects: [{ path: A, name: 'alpha' }],
  everywhere: 'everywhere',
  summaries: false,
};

export const CHANGE: ServerChange = {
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

export const HAIKU = 'claude-haiku-5-5';
export const OPUS = 'claude-opus-5-5';

/** The model list, with the Test connection summary set to Haiku. */
export function serverModels(): ClaudeModels {
  const base = claudeModels();
  return {
    ...base,
    features: [
      ...base.features,
      {
        key: 'mcp_summary',
        label: 'Say what an MCP server does, after a test',
        starts: 'click',
        default: HAIKU,
        setting: 'model_mcp_summary',
        allowed: ['claude-fable-5-2', OPUS, HAIKU],
        never: [],
        never_why: '',
        current: HAIKU,
      },
    ],
  };
}

export function job(status: JobView['status']): JobView {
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
export class FakeEngine {
  handlers: ((e: EngineEvent) => void)[] = [];
  lists = 0;
  testReply: unknown = null;
  list: ServersList = LIST;
  tests: Record<string, unknown>[] = [];
  /** Every servers.leave call, as sent. */
  leaves: Record<string, unknown>[] = [];

  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers = [...this.handlers, handler];
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }

  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    if (method === 'servers.list') this.lists++;
    if (method === 'servers.leave') this.leaves = [...this.leaves, params];
    if (method === 'servers.test') {
      this.tests = [...this.tests, params];
      return Promise.resolve(this.testReply as T);
    }
    if (method === 'claude.models') return Promise.resolve(serverModels() as T);
    return Promise.resolve((method === 'servers.list' ? this.list : job('running')) as T);
  }

  emit(event: string, data: Record<string, unknown>): void {
    this.handlers.forEach((h) => h({ event, data } as EngineEvent));
  }
}

export interface Rig {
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

export async function setup(list: ServersList = LIST): Promise<Rig> {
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
