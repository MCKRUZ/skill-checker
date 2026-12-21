import { Engine } from './engine';
import { JobView } from './models';

export interface JobOutcome<T> {
  readonly status: JobView['status'];
  readonly error: string;
  readonly result: T;
}

export interface Settled<T> {
  /** What the call returned. */
  readonly answer: T;
  /** The job it started, once finished; null when it started none. */
  readonly job: JobOutcome<unknown> | null;
}

/** The job a call started, whether it returned the job itself or named it as `job`. */
function startedJob(answer: unknown): { id: string } | null {
  const a = answer as { id?: unknown; status?: unknown; job?: { id?: unknown } } | null;
  if (a?.job && typeof a.job.id === 'string') return { id: a.job.id };
  return a && typeof a.id === 'string' && a.status === 'running' ? { id: a.id } : null;
}

/**
 * Make a call and, when it starts a job, wait for that job to finish. It listens before calling, so a job that
 * finishes before the call returns is still caught. A failed call rejects, as the call itself would.
 */
export async function settled<T>(
  engine: Engine,
  method: string,
  params: Record<string, unknown>,
): Promise<Settled<T>> {
  const finished = new Map<string, Record<string, unknown>>();
  let wanted = '';
  let settle: (data: Record<string, unknown>) => void = () => undefined;
  const done = new Promise<Record<string, unknown>>((resolve) => (settle = resolve));
  const stop = engine.on((e) => {
    if (e.event !== 'job.finished') return;
    const id = String(e.data['id'] ?? '');
    if (id === wanted) settle(e.data);
    else finished.set(id, e.data);
  });
  try {
    const answer = await engine.call<T>(method, params);
    const job = startedJob(answer);
    if (!job) return { answer, job: null };
    wanted = job.id;
    const early = finished.get(job.id);
    if (early) settle(early);
    const data = await done;
    return {
      answer,
      job: {
        status: data['status'] as JobView['status'],
        error: String(data['error'] ?? ''),
        result: data['result'],
      },
    };
  } finally {
    stop();
  }
}

/** Start an engine job and wait for it to finish. */
export async function jobResult<T>(
  engine: Engine,
  method: string,
  params: Record<string, unknown>,
): Promise<JobOutcome<T>> {
  const { job } = await settled<JobView>(engine, method, params);
  if (!job) throw new Error(`${method} started no job`);
  return job as JobOutcome<T>;
}
