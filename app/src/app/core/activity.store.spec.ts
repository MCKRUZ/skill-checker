import { TestBed } from '@angular/core/testing';
import { ActivityStore } from './activity.store';
import { Engine } from './engine';
import { EngineEvent, JobView } from './models';

/** Stands in for the engine: no process, events are pushed by the test. */
class FakeEngine {
  private handlers: ((e: EngineEvent) => void)[] = [];
  jobs: JobView[] = [];

  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers = [...this.handlers, handler];
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }

  call<T>(method: string): Promise<T> {
    return Promise.resolve((method === 'jobs.list' ? this.jobs : {}) as T);
  }

  emit(event: string, data: Record<string, unknown>): void {
    this.handlers.forEach((h) => h({ event, data } as EngineEvent));
  }
}

function job(overrides: Partial<JobView>): JobView {
  return {
    id: 'job1',
    kind: 'pipeline',
    title: 'Workflow on 2 skills',
    subject: 'skA',
    status: 'running',
    started_at: '2026-12-14T00:00:00Z',
    finished_at: '',
    error: '',
    claims: [],
    progress: {},
    ...overrides,
  };
}

function setup(seed: JobView[] = []): { store: ActivityStore; engine: FakeEngine } {
  const engine = new FakeEngine();
  engine.jobs = seed;
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  return { store: TestBed.inject(ActivityStore), engine };
}

describe('ActivityStore', () => {
  it('should follow a workflow job from one skill to the next', () => {
    const { store, engine } = setup();
    engine.emit('job.started', { ...job({ claims: ['skA', 'skB'] }), job: 'job1' });

    expect(store.jobFor('skA')?.id).toBe('job1');
    expect(store.queuedIn('skB')?.id).toBe('job1');

    engine.emit('job.progress', { job: 'job1', subject: 'skB', text: 'Checking skB' });

    expect(store.jobFor('skA')).toBeUndefined();
    expect(store.jobFor('skB')?.id).toBe('job1');
    expect(store.queuedIn('skA')?.id).toBe('job1');
    expect(store.jobs()[0].progress.text).toBe('Checking skB');
  });

  it('should treat a skill as busy while any running job claims it, and free it when the job ends', () => {
    const { store, engine } = setup();
    engine.emit('job.started', { ...job({ claims: ['skA', 'skB'] }), job: 'job1' });
    expect(store.busy('skB')).toBe(true);
    expect(store.busy('skC')).toBe(false);

    engine.emit('job.finished', {
      ...job({ status: 'done', claims: ['skA', 'skB'] }),
      job: 'job1',
    });

    expect(store.busy('skA')).toBe(false);
    expect(store.busy('skB')).toBe(false);
  });

  it('should end live check progress when the check is scored, even though the workflow job goes on', () => {
    const { store, engine } = setup();
    engine.emit('job.started', { ...job({}), job: 'job1' });
    engine.emit('check.started', { job: 'job1', subject: 'skA', total: 3 });
    engine.emit('check.tool_done', {
      job: 'job1',
      subject: 'skA',
      tool: 't1',
      display: 'T1',
      status: 'ok',
      findings: 2,
      done: 1,
      total: 3,
    });
    expect(store.checkFor('skA')?.done).toBe(1);

    engine.emit('check.skill_scored', { job: 'job1', subject: 'skA', verdict: 'REVIEW' });

    expect(store.checkFor('skA')).toBeUndefined();
    expect(store.jobFor('skA')?.status).toBe('running');
    expect(store.log()[0].text).toBe('Verdict REVIEW');
  });

  it('should build check progress from a tool result when the start event was missed', () => {
    const { store, engine } = setup();
    engine.emit('check.tool_done', {
      job: 'job2',
      subject: 'skA',
      tool: 't1',
      display: 'T1',
      status: 'ok',
      findings: 0,
      done: 2,
      total: 5,
    });

    const c = store.checkFor('skA');
    expect(c?.total).toBe(5);
    expect(c?.done).toBe(2);
    expect(c?.tools.map((t) => t.tool)).toEqual(['t1']);
  });

  it('should replace a tool entry rather than add a second one when it finishes', () => {
    const { store, engine } = setup();
    engine.emit('check.started', { job: 'job1', subject: 'skA', total: 2 });
    engine.emit('check.tool_started', { job: 'job1', subject: 'skA', tool: 't1', display: 'T1' });
    engine.emit('check.tool_done', {
      job: 'job1',
      subject: 'skA',
      tool: 't1',
      display: 'T1',
      status: 'error',
      reason: 'boom',
      done: 1,
      total: 2,
    });

    const tools = store.checkFor('skA')?.tools ?? [];
    expect(tools.length).toBe(1);
    expect(tools[0].status).toBe('error');
    expect(store.log()[0]).toMatchObject({ text: 'T1: error: boom', tone: 'warn' });
  });

  it('should pick up a check that was already running when the window opened', async () => {
    const running = job({
      id: 'job3',
      subject: 'skZ',
      progress: { check: { total: 4, done: 3, tools: [] } } as JobView['progress'],
    });
    const { store } = setup([running, job({ id: 'old', status: 'done' })]);
    await Promise.resolve();

    expect(store.checkFor('skZ')?.done).toBe(3);
    expect(store.running().map((j) => j.id)).toEqual(['job3']);
  });
});
