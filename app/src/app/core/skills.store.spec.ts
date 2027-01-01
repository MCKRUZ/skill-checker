import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';
import { Engine } from './engine';
import { EngineEvent } from './models';
import { SkillsStore } from './skills.store';

/** Stands in for the engine: no process, events are pushed by the test. */
class FakeEngine {
  private handlers: ((e: EngineEvent) => void)[] = [];

  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers = [...this.handlers, handler];
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }

  /** Every method asked for, and the skills.list replies still to come when `slow`. */
  readonly asked: string[] = [];
  readonly pending: (() => void)[] = [];

  constructor(private readonly slow = false) {}

  call<T>(method: string): Promise<T> {
    this.asked.push(method);
    if (!this.slow || method !== 'skills.list') return Promise.resolve([] as T);
    return new Promise((r) => this.pending.push(() => r([] as T)));
  }

  emit(event: string, data: Record<string, unknown>): void {
    this.handlers.forEach((h) => h({ event, data } as EngineEvent));
  }
}

function setup(slow = false): { store: SkillsStore; engine: FakeEngine } {
  const engine = new FakeEngine(slow);
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  return { store: TestBed.inject(SkillsStore), engine };
}

describe('SkillsStore change tracking', () => {
  it('should keep a skill change that another event follows at once', () => {
    // An import says "skill changed" and then "job finished" about its source; the page saw only the last one
    // and never showed the new version.
    const { store, engine } = setup();
    engine.emit('skill.changed', { job: 'j1', subject: 'C:\\src', skill_id: 'skA' });
    engine.emit('job.finished', { job: 'j1', subject: 'C:\\src' });

    expect(store.revisionOf('skA')).toBe(1);
  });

  it("should not count another skill's changes", () => {
    const { store, engine } = setup();
    engine.emit('skill.changed', { job: 'j1', subject: 'skB', skill_id: 'skB' });

    expect(store.revisionOf('skA')).toBe(0);
    expect(store.revisionOf('skB')).toBeGreaterThan(0);
  });

  it('should not ask for the skills again while the first answer is still coming', async () => {
    // Opening the app reads the logs twice, and each read ends as a job while the pages are still loading.
    const { store, engine } = setup(true);
    const lists = () => engine.asked.filter((m) => m === 'skills.list').length;
    void store.refresh();
    void store.refresh();
    expect(lists()).toBe(1);
    engine.pending[0]();
    await new Promise((r) => setTimeout(r));
    expect(lists()).toBe(2);
  });
});
