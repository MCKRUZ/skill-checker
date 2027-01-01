/**
 * Wraps a load so that it never runs twice at once. Asked again while it runs, it runs once more when it has ended,
 * however often it was asked: a page still filling isn't held up by reading everything again, and still ends up
 * showing the latest. The promise ends with a load that began after the call, so it never stands for an older read.
 */
export function oneAtATime(load: () => Promise<void>): () => Promise<void> {
  let running: Promise<void> | null = null;
  let next: Promise<void> | null = null;

  const start = (): Promise<void> => {
    const run = load().finally(() => {
      if (running === run) running = null;
    });
    running = run;
    return run;
  };
  const startNext = (): Promise<void> => {
    next = null;
    return start();
  };

  return () => {
    if (next) return next;
    if (!running) return start();
    next = running.then(startNext, startNext);
    return next;
  };
}
