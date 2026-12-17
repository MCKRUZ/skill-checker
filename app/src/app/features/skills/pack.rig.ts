import { EngineEvent } from '../../core/models';
import { PackList } from '../../core/pack-models';

/** Test stand-ins shared by the pack panels' specs (kept out of a spec file, so no spec runs twice). */
export const PACKS: PackList = {
  installer_ready: true,
  installer: 'skills@1.11.0',
  packs: [
    {
      repo: 'JuliusBrussee/caveman',
      skills: [
        { name: 'caveman', copy: true, in_claude: true, runs: 9 },
        { name: 'lean-build', copy: true, in_claude: true, runs: 0 },
        { name: 'verify-and-stop', copy: true, in_claude: false, runs: 1 },
      ],
    },
    { repo: 'mattpocock/skills', skills: [{ name: 'tdd', copy: true, in_claude: true, runs: 3 }] },
  ],
  removed: [],
};

/** Stands in for the engine: jobs finish as soon as they start, with the result set here. */
export class FakePackEngine {
  calls: [string, Record<string, unknown>][] = [];
  outcome: Record<string, unknown> = { status: 'done', error: '', result: null };
  private handlers: ((e: EngineEvent) => void)[] = [];
  constructor(public list: PackList = PACKS) {}
  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers = [...this.handlers, handler];
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls = [...this.calls, [method, params]];
    if (method === 'packs.list') return Promise.resolve(this.list as T);
    const id = `job_${this.calls.length}`;
    setTimeout(() =>
      this.handlers.forEach((h) => h({ event: 'job.finished', data: { id, ...this.outcome } })),
    );
    return Promise.resolve({ id, status: 'running' } as T);
  }
  made(method: string): Record<string, unknown>[] {
    return this.calls.filter(([m]) => m === method).map(([, p]) => p);
  }
}
