import { describe, expect, it } from 'vitest';
import { EngineEvent } from './models';
import { jobResult } from './job-result';

/** An engine whose job can finish before or after the call that started it returns. */
class FakeEngine {
  private handlers: ((e: EngineEvent) => void)[] = [];
  finishFirst = false;
  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers = [...this.handlers, handler];
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }
  listening(): number {
    return this.handlers.length;
  }
  finish(id: string, data: Record<string, unknown>): void {
    this.handlers.forEach((h) => h({ event: 'job.finished', data: { id, ...data } }));
  }
  call<T>(_method: string, _params: Record<string, unknown>): Promise<T> {
    if (this.finishFirst) this.finish('job_1', { status: 'done', result: 'early' });
    return Promise.resolve({ id: 'job_1', status: 'running' } as T);
  }
}

describe('jobResult', () => {
  it('should resolve with the finished job, then stop listening', async () => {
    const engine = new FakeEngine();
    const pending = jobResult<string>(engine as never, 'x.start', {});
    await Promise.resolve();
    engine.finish('job_other', { status: 'done', result: 'not mine' });
    engine.finish('job_1', { status: 'done', error: '', result: 'mine' });
    expect(await pending).toEqual({ status: 'done', error: '', result: 'mine' });
    expect(engine.listening()).toBe(0);
  });

  it('should catch a job that finishes before its start call returns', async () => {
    const engine = new FakeEngine();
    engine.finishFirst = true;
    expect((await jobResult<string>(engine as never, 'x.start', {})).result).toBe('early');
  });
});
