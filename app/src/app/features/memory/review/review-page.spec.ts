import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../../core/engine';
import { EngineEvent } from '../../../core/models';
import { Notifier } from '../../../core/notifier';
import { ReviewEstimate, ReviewResult, ReviewView } from '../../../core/review-models';
import { claudeModels } from '../../../shared/claude-models.testing';
import { ReviewPage } from './review-page';
import { item, result } from './review-words.spec';

function models() {
  const view = claudeModels();
  const feature = (key: string, current: string) => ({
    ...view.features[0],
    key,
    setting: `model_${key}`,
    current,
  });
  return {
    ...view,
    features: [
      ...view.features,
      feature('review', 'claude-opus-5-5'),
      feature('review_check', 'claude-fable-5-2'),
    ],
  };
}

const ESTIMATE: ReviewEstimate = {
  scope: 'user',
  files: 2,
  pieces: 3,
  steps: [
    { step: 'review', model: 'claude-opus-5-5', usd: 1.5 },
    { step: 'check', model: 'claude-fable-5-2', usd: 2 },
  ],
  total_usd: 3.5,
  limit_usd: 10,
  model: 'claude-opus-5-5',
  check_model: 'claude-fable-5-2',
  research_kept: true,
};

function done(decisions: ReviewView['decisions'] = {}): ReviewView {
  return {
    review: {
      id: 'rv_1',
      scope: 'user',
      status: 'done',
      model: 'claude-opus-5-5',
      check_model: 'claude-fable-5-2',
      at: new Date().toISOString(),
      cost_usd: 2.4,
      error: null,
    },
    result: result([
      item({ id: '0.1', piece: '0.1', title: 'Testing' }),
      item({ id: '0.0', piece: '0.0', rec: 'keep', title: 'Intro', proposed: '' }),
    ]),
    decisions,
    changed_files: [],
    applied: null,
  };
}

class FakeEngine {
  readonly calls: { method: string; params: Record<string, unknown> }[] = [];
  latest: ReviewView = { review: null };
  on(_h: (e: EngineEvent) => void): () => void {
    return () => undefined;
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    const decided = (choice: string) =>
      done({ '0.1': { item: '0.1', choice, note: '', piece_hash: '', at: '' } } as never);
    const replies: Record<string, unknown> = {
      'claude.models': models(),
      'review.scopes': { scopes: [{ id: 'user', label: 'Your own files (every project)' }] },
      'review.latest': this.latest,
      'review.estimate': ESTIMATE,
      'review.start': { id: 'job_1', status: 'running' },
      'review.decide': decided(String(params['choice'])),
      'review.preview': {
        files: [
          {
            name: 'CLAUDE.md',
            before: '# Global\n## Testing\nRun tests.\n',
            after: '# Global\n## Testing\nRun python -m pytest.\n',
          },
        ],
      },
      'review.apply': {
        ...decided('proposal'),
        applied: { at: new Date().toISOString(), changes: ['fc_1'], files: ['CLAUDE.md'] },
      },
      'review.talk': { id: 'job_2', status: 'running' },
      'jobs.list': [],
    };
    return Promise.resolve((replies[method] ?? null) as T);
  }
}

async function setup(engine: FakeEngine) {
  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      { provide: Engine, useValue: engine },
      { provide: Notifier, useValue: { error: vi.fn(), good: vi.fn(), info: vi.fn() } },
    ],
  });
  const fixture = TestBed.createComponent(ReviewPage);
  const settle = async () => {
    for (let i = 0; i < 4; i++) {
      fixture.detectChanges();
      await fixture.whenStable();
      await new Promise((r) => setTimeout(r));
    }
    fixture.detectChanges();
  };
  await settle();
  const el = fixture.nativeElement as HTMLElement;
  const button = (text: string) =>
    [...el.querySelectorAll('button')].find(
      (b) => b.textContent!.trim() === text,
    ) as HTMLButtonElement;
  const called = (method: string) =>
    engine.calls.filter((c) => c.method === method).map((c) => c.params);
  return { el, settle, button, called, text: () => el.textContent!.replace(/\s+/g, ' ') };
}

afterEach(() => vi.restoreAllMocks());

describe('ReviewPage', () => {
  it('should show what a review does and costs before it runs, and start only after a yes', async () => {
    const engine = new FakeEngine();
    const { button, called, settle, text } = await setup(engine);
    expect(text()).toContain('Independent check by another model');
    expect(text()).toContain('Expected about $3.50 in all; it stops at $10.00');
    expect(called('review.estimate').at(-1)).toEqual({
      scope: 'user',
      model: 'claude-opus-5-5',
      check_model: 'claude-fable-5-2',
    });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    button('Review with Claude').click();
    await settle();
    expect(called('review.start')).toEqual([]);
    expect(confirm.mock.calls[0][0]).toContain('stops at $10.00');
    confirm.mockReturnValue(true);
    button('Review with Claude').click();
    await settle();
    expect(called('review.start')).toEqual([
      { scope: 'user', model: 'claude-opus-5-5', check_model: 'claude-fable-5-2' },
    ]);
  });

  it('should open on the first piece to decide, marked in its file, with its evidence and proposal', async () => {
    const engine = new FakeEngine();
    engine.latest = done();
    const { el, text } = await setup(engine);
    expect(text()).toContain('0 of 1 decided');
    // "To decide" leaves out advice to keep a piece as it is.
    expect([...el.querySelectorAll('.item .title')].map((t) => t.textContent)).toEqual(['Testing']);
    expect(el.querySelector('.piece.on')?.textContent).toContain('## Testing');
    expect(el.querySelectorAll('.piece').length).toBe(2);
    expect(text()).toContain('python -m pytest');
    expect(el.querySelector('.proposed')?.textContent).toContain('Run python -m pytest.');
  });

  it('should save a decision with its note, then show and apply the changes it makes', async () => {
    const engine = new FakeEngine();
    engine.latest = done();
    const { el, button, called, settle, text } = await setup(engine);
    const note = el.querySelector('.note textarea') as HTMLTextAreaElement;
    note.value = 'Yes, once is enough';
    note.dispatchEvent(new Event('input'));
    button('Use the new text').click();
    await settle();
    expect(called('review.decide')).toEqual([
      { id: 'rv_1', item: '0.1', choice: 'proposal', note: 'Yes, once is enough' },
    ]);
    expect(text()).toContain('1 of 1 decided');
    button('See the changes (1)').click();
    await settle();
    expect([...el.querySelectorAll('.diff .del')].map((l) => l.textContent!.trim())).toEqual([
      '− Run tests.',
    ]);
    expect([...el.querySelectorAll('.diff .add')].map((l) => l.textContent!.trim())).toEqual([
      '+ Run python -m pytest.',
    ]);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    button('Apply these changes').click();
    await settle();
    expect(called('review.apply')).toEqual([{ id: 'rv_1' }]);
    expect(button('Undo')).toBeDefined();
  });

  it('should talk a piece through only with a note, sending the model picked for it', async () => {
    const engine = new FakeEngine();
    engine.latest = done();
    const { el, button, called, settle } = await setup(engine);
    expect(button('Talk it through').disabled).toBe(true);
    const note = el.querySelector('.note textarea') as HTMLTextAreaElement;
    note.value = 'I still use pytest.exe at work';
    note.dispatchEvent(new Event('input'));
    await settle();
    const menu = el.querySelector('.advice select') as HTMLSelectElement;
    menu.value = 'claude-haiku-5-5';
    menu.dispatchEvent(new Event('change'));
    await settle();
    button('Talk it through').click();
    await settle();
    expect(called('review.talk')).toEqual([
      {
        id: 'rv_1',
        item: '0.1',
        note: 'I still use pytest.exe at work',
        model: 'claude-haiku-5-5',
      },
    ]);
  });

  it('should warn when the review was not checked by a second model', async () => {
    const engine = new FakeEngine();
    const view = done();
    engine.latest = {
      ...view,
      result: { ...(view.result as ReviewResult), checked: false, check_note: 'Not checked: it stopped' },
    };
    const { text } = await setup(engine);
    expect(text()).toContain('Not checked: it stopped. Treat this advice with more care.');
  });
});
