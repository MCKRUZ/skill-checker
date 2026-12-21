import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { HookCard, HookExplainStatus } from '../../core/hook-models';
import { HookBoardPanel } from './hook-board';
import { card } from './hook-board-words.spec';

/** Answers the board's reads from `cards` and `status`, and records what it was asked to do. */
class FakeEngine {
  readonly calls: { method: string; params: Record<string, unknown> }[] = [];
  cards: HookCard[] = [];
  status: HookExplainStatus = {
    enabled: true,
    limit_usd: 10,
    spent_today_usd: 0,
    room_today: true,
    waiting: 0,
    job: null,
  };
  private handlers: ((e: EngineEvent) => void)[] = [];

  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers.push(handler);
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }

  send(event: string, data: Record<string, unknown>): void {
    this.handlers.forEach((h) => h({ event, data } as EngineEvent));
  }

  async call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    if (method === 'hooks.review') return { hooks: this.cards, logs_read: true } as T;
    if (method === 'hooks.explain_status') return this.status as T;
    return {} as T;
  }
}

async function setup(engine: FakeEngine) {
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(HookBoardPanel);
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    for (let i = 0; i < 4; i++) {
      await new Promise((r) => setTimeout(r));
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  const column = (id: string) => el().querySelector(`.column.${id}`) as HTMLElement;
  const text = (node: Element | null) => node?.textContent?.replace(/\s+/g, ' ').trim() ?? '';
  const button = (node: Element, label: string) =>
    [...node.querySelectorAll<HTMLButtonElement>('button')].find(
      (b) => b.textContent!.trim() === label,
    );
  await settle();
  return { fixture, el, settle, column, text, button };
}

describe('HookBoardPanel', () => {
  afterEach(() => vi.restoreAllMocks());

  it('should put each hook in its column with why it is there', async () => {
    const engine = new FakeEngine();
    engine.cards = [
      card({
        id: 'a',
        group: 'look',
        purpose: 'Loads lessons',
        reasons: ['It names the folder ~/.claude/skills/learned, which isn’t on this PC.'],
      }),
      card({ id: 'b', group: 'kept', kept_reason: 'Guards pushes.' }),
    ];
    const { column, text } = await setup(engine);
    expect(text(column('look'))).toContain('Loads lessons');
    expect(text(column('look'))).toContain('which isn’t on this PC');
    expect(text(column('kept'))).toContain('Guards pushes.');
    expect(column('off').classList).toContain('empty');
  });

  it('should keep a hook with the reason given, and do nothing when the prompt is cancelled', async () => {
    const engine = new FakeEngine();
    engine.cards = [card({ id: 'a' })];
    const { column, button, settle } = await setup(engine);
    vi.spyOn(window, 'prompt').mockReturnValueOnce(null).mockReturnValueOnce('It works');
    button(column('unreviewed'), 'Keep')!.click();
    await settle();
    expect(engine.calls.some((c) => c.method === 'hooks.keep')).toBe(false);
    button(column('unreviewed'), 'Keep')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'hooks.keep')?.params).toEqual({
      id: 'a',
      reason: 'It works',
    });
  });

  it('should hand turning off and putting back to the page, which keeps its confirm and Undo', async () => {
    const engine = new FakeEngine();
    engine.cards = [
      card({ id: 'a' }),
      card({ id: 'x', group: 'off', aside_id: 'x', scope: '', can_turn_off: false }),
    ];
    const { fixture, column, button } = await setup(engine);
    const off: HookCard[] = [];
    const back: string[] = [];
    fixture.componentInstance.turnOff.subscribe((c) => off.push(c));
    fixture.componentInstance.putBack.subscribe((id) => back.push(id));
    button(column('unreviewed'), 'Turn off')!.click();
    button(column('off'), 'Put back')!.click();
    expect(off.map((c) => c.id)).toEqual(['a']);
    expect(back).toEqual(['x']);
    expect(engine.calls.map((c) => c.method)).not.toContain('hooks.turn_off');
  });

  it('should ask before spending on Explain now, and follow the run’s progress', async () => {
    const engine = new FakeEngine();
    engine.status = { ...engine.status, waiting: 3 };
    const { el, text, button, settle } = await setup(engine);
    const bar = el().querySelector('.explain-bar')!;
    vi.spyOn(window, 'confirm').mockReturnValueOnce(false);
    button(bar, 'Explain them now')!.click();
    await settle();
    expect(engine.calls.map((c) => c.method)).not.toContain('hooks.explain_all');

    engine.status = { ...engine.status, job: { id: 'j', progress: {} } };
    engine.send('job.started', { job: 'j', subject: 'hooks' });
    engine.send('job.progress', { job: 'j', subject: 'hooks', done: 1, total: 3, spent_usd: 0.04 });
    await settle();
    expect(text(el().querySelector('.explain-bar'))).toContain('1 of 3 · $0.040 so far');
    expect(button(el().querySelector('.explain-bar')!, 'Stop')).toBeTruthy();
  });

  it('should ignore progress from other jobs', async () => {
    const engine = new FakeEngine();
    engine.status = { ...engine.status, waiting: 3 };
    const { el, text, settle } = await setup(engine);
    engine.send('job.progress', { job: 'k', subject: 'skills', done: 5, total: 9 });
    await settle();
    expect(text(el().querySelector('.explain-bar'))).not.toContain('5 of 9');
  });
});
