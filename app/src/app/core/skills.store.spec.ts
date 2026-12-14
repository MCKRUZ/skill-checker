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

  call<T>(): Promise<T> {
    return Promise.resolve([] as T);
  }

  emit(event: string, data: Record<string, unknown>): void {
    this.handlers.forEach((h) => h({ event, data } as EngineEvent));
  }
}

function setup(): { store: SkillsStore; engine: FakeEngine } {
  const engine = new FakeEngine();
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
});
