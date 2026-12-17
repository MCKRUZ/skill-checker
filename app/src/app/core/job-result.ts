import { Engine } from './engine';
import { JobView } from './models';

export interface JobOutcome<T> {
  readonly status: JobView['status'];
  readonly error: string;
  readonly result: T;
}

/**
 * Start an engine job and wait for it to finish. It listens before starting, so a job that finishes before the
 * start call returns is still caught. A failed start rejects, as the call itself would.
 */
export async function jobResult<T>(
  engine: Engine,
  method: string,
  params: Record<string, unknown>,
): Promise<JobOutcome<T>> {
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
    const job = await engine.call<JobView>(method, params);
    wanted = job.id;
    const early = finished.get(job.id);
    if (early) settle(early);
    const data = await done;
    return {
      status: data['status'] as JobView['status'],
      error: String(data['error'] ?? ''),
      result: data['result'] as T,
    };
  } finally {
    stop();
  }
}
