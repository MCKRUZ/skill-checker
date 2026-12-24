import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';
import { claudeModels } from '../../shared/claude-models.testing';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { HookDetail, HookInfo } from '../../core/hook-models';
import { HookDetailPanel } from './hook-detail';
import { detailOf } from './hook-detail-words.spec';
import { claudeOf, offerOf } from './hook-fix-words.spec';
import { hook } from './hook-words.spec';

/** Answers hooks.detail from `details`, and finishes a hooks.explain job the way the engine does. */
class FakeEngine {
  readonly calls: { method: string; params: Record<string, unknown> }[] = [];
  readonly details = new Map<string, HookDetail>();
  private handlers: ((e: EngineEvent) => void)[] = [];
  hold: Promise<void> | null = null;
  claude = claudeOf({ can_ask: true, why_not: '' });
  explained: Record<string, unknown> = {
    status: 'done',
    result: {
      text: 'It stops force pushes.',
      cost_usd: 0.04,
      at: '2026-12-21T10:00:00Z',
      model: 'm',
    },
  };

  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers.push(handler);
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }

  async call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    if (method === 'claude.models') return claudeModels() as T;
    if (method === 'hooks.detail') {
      if (this.hold) await this.hold;
      return this.details.get(String(params['id'])) as T;
    }
    if (method === 'hooks.explain') {
      setTimeout(() =>
        this.handlers.forEach((h) =>
          h({
            event: 'job.finished',
            data: { id: 'job_1', error: '', ...this.explained },
          } as EngineEvent),
        ),
      );
      return { id: 'job_1', status: 'running' } as T;
    }
    if (method === 'hooks.fixes') return offerOf({ id: String(params['id']) }) as T;
    if (method === 'hooks.fix_claude') return this.claude as T;
    throw new Error(`unexpected ${method}`);
  }
}

async function setup(engine: FakeEngine, h: HookInfo) {
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(HookDetailPanel);
  fixture.componentRef.setInput('hook', h);
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    for (let i = 0; i < 4; i++) {
      await new Promise((r) => setTimeout(r));
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  const text = (sel: string) =>
    el().querySelector(sel)?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
  const button = (label: string) =>
    [...el().querySelectorAll<HTMLButtonElement>('button')].find(
      (b) => b.textContent!.trim() === label,
    );
  await settle();
  return { fixture, el, settle, text, button };
}

describe('HookDetailPanel', () => {
  it('should show the whole opening note in place of the short purpose once it is read', async () => {
    const engine = new FakeEngine();
    const h = hook({ purpose: 'Stops force pushes.', purpose_from: 'script' });
    engine.details.set(
      h.id,
      detailOf({ note: 'Stops force pushes.\n\nIt reads the command first.' }),
    );
    const { text } = await setup(engine, h);
    expect(text('.why .note-text')).toBe('Stops force pushes. It reads the command first.');
    // Only reads: the details, the fixes on offer and the model choices. Nothing asks Claude.
    expect(engine.calls.map((c) => c.method).sort()).toEqual([
      'claude.models',
      'hooks.detail',
      'hooks.fix_claude',
      'hooks.fixes',
    ]);
  });

  it('should list what the code suggests with its line, how often its moment came and its history', async () => {
    const engine = new FakeEngine();
    const h = hook();
    engine.details.set(
      h.id,
      detailOf({
        traits: [{ code: 'blocks', line: 12 }],
        moment: {
          happened: 40,
          wait: { moments: 3, typical_ms: 200, worst_ms: 900, exact: false },
          days: 30,
        },
        history: {
          file: { created: '2026-01-02T12:00:00Z', changed: null },
          git: null,
          added: null,
        },
      }),
    );
    const { text } = await setup(engine, h);
    expect(text('.suggests li')).toBe(
      'Can stop Claude: it exits with code 2, or answers “block” or “deny”. line 12',
    );
    expect(text('.cost')).toContain(
      'Its moment came 40 times in the last 30 days (matching tool calls).',
    );
    expect(text('.cost')).toContain('At least 200 ms');
    expect(text('.history dd')).toBe('2 Jan 2026');
    expect(text('.history')).toContain('isn’t in git');
  });

  it('should explain only when pressed, then show the answer and what it cost', async () => {
    const engine = new FakeEngine();
    const h = hook();
    engine.details.set(h.id, detailOf());
    const { text, button, settle } = await setup(engine, h);
    expect(engine.calls.some((c) => c.method === 'hooks.explain')).toBe(false);
    expect(text('.explain')).toContain('Costs at most $0.25');
    button('Explain with Claude')!.click();
    await settle();
    expect(engine.calls.at(-1)).toEqual({
      method: 'hooks.explain',
      params: { id: h.id, model: 'claude-haiku-5-5' },
    });
    expect(text('.explain .answer')).toBe('It stops force pushes.');
    expect(text('.explain')).toContain('cost $0.040');
    expect(button('Ask again')).toBeTruthy();
  });

  it('should say why a hook can’t be explained and offer no button', async () => {
    const engine = new FakeEngine();
    const h = hook();
    engine.details.set(h.id, detailOf({ can_explain: false, why_not: 'Its script is 90 KB.' }));
    const { text, button } = await setup(engine, h);
    expect(text('.explain')).toContain('Its script is 90 KB.');
    expect(button('Explain with Claude')).toBeUndefined();
  });

  it('should never show one hook’s details under another chosen while they loaded', async () => {
    const engine = new FakeEngine();
    const first = hook({ id: 'a' });
    const second = hook({ id: 'b' });
    engine.details.set('a', detailOf({ id: 'a', note: 'About A.' }));
    engine.details.set('b', detailOf({ id: 'b', note: 'About B.' }));
    let release: () => void = () => undefined;
    engine.hold = new Promise<void>((r) => (release = r));
    const { fixture, settle, text } = await setup(engine, first);
    fixture.componentRef.setInput('hook', second);
    engine.hold = null;
    await settle();
    release();
    await settle();
    expect(text('.why .note-text')).toBe('About B.');
  });
  it('should offer Claude’s fix only for a hook something was found wrong with', async () => {
    const engine = new FakeEngine();
    const fine = hook({ id: 'a' });
    const slipped = hook({ id: 'b' });
    engine.details.set('a', detailOf({ id: 'a' }));
    engine.details.set(
      'b',
      detailOf({ id: 'b', found: [{ code: 'matcher_rule', text: 'Its matcher never matches.' }] }),
    );
    const first = await setup(engine, fine);
    expect(first.button('Fix with Claude')).toBeUndefined();
    first.fixture.componentRef.setInput('hook', slipped);
    await first.settle();
    expect(first.button('Fix with Claude')).toBeDefined();
  });
});
