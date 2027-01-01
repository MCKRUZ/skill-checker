import { describe, expect, it } from 'vitest';
import { oneAtATime } from './one-at-a-time';

/** A load whose runs the test ends by hand. */
function slowLoad() {
  const ends: { done: () => void; fail: () => void }[] = [];
  const load = oneAtATime(
    () =>
      new Promise<void>((resolve, reject) =>
        ends.push({ done: resolve, fail: () => reject(new Error('the engine stopped')) }),
      ),
  );
  return { load, ends };
}
const settle = () => new Promise((r) => setTimeout(r));

describe('oneAtATime', () => {
  it('should load once more, and only once, when asked again while loading', async () => {
    const { load, ends } = slowLoad();
    void load();
    void load();
    void load();
    expect(ends.length).toBe(1);
    ends[0].done();
    await settle();
    expect(ends.length).toBe(2);
    ends[1].done();
    await settle();
    expect(ends.length).toBe(2);
  });

  it('should keep a caller waiting until a load that began after it asked has ended', async () => {
    const { load, ends } = slowLoad();
    void load();
    let fresh = false;
    void load().then(() => (fresh = true));
    ends[0].done();
    await settle();
    expect(fresh).toBe(false); // the first load may have read what was there before the change
    ends[1].done();
    await settle();
    expect(fresh).toBe(true);
  });

  it('should load again at once when nothing is loading, even after a failure', async () => {
    const { load, ends } = slowLoad();
    const failed = load().catch((e: Error) => e.message);
    const next = load();
    ends[0].fail();
    expect(await failed).toBe('the engine stopped');
    await settle();
    ends[1].done();
    await next;
    void load();
    expect(ends.length).toBe(3);
  });
});
