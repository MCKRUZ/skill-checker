import { TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { claudeModels } from '../../shared/claude-models.testing';
import { Engine } from '../../core/engine';
import {
  HookClaudeFixStatus,
  HookFixDone,
  HookFixOffer,
  HookVerdict,
} from '../../core/hook-models';
import { EngineEvent } from '../../core/models';
import { HookFixPanel } from './hook-fix';
import { claudeOf, offerOf, proposalOf, ruleFix, timeoutFix, trialOf } from './hook-fix-words.spec';
import { hook } from './hook-words.spec';

/** Answers the fix calls the way the engine does; Claude's question finishes as a job. */
class FakeEngine {
  readonly calls: { method: string; params: Record<string, unknown> }[] = [];
  private handlers: ((e: EngineEvent) => void)[] = [];
  offer: HookFixOffer = offerOf();
  claude: HookClaudeFixStatus = claudeOf();
  /** What hooks.fix_claude says once Claude has answered. */
  answered: HookClaudeFixStatus | null = null;

  on(handler: (e: EngineEvent) => void): () => void {
    this.handlers.push(handler);
    return () => (this.handlers = this.handlers.filter((h) => h !== handler));
  }

  async call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    if (method === 'claude.models') return claudeModels() as T;
    const answers: Record<string, unknown> = {
      'hooks.fixes': this.offer,
      'hooks.fix_claude': this.claude,
      'hooks.fix_preview': { before: 'BEFORE', after: 'AFTER' },
      'hooks.fix_try': trialOf(),
      'hooks.fix_apply': { change_id: 'sw_1', text: 'Fixed a PreToolUse hook' },
      'hooks.fix_claude_apply': {
        change_id: 'sw_2',
        script_change_id: 'fc_1',
        text: 'Fixed a PreToolUse hook',
      },
    };
    if (method === 'hooks.fix_claude_ask') {
      if (this.answered) this.claude = this.answered;
      setTimeout(() =>
        this.handlers.forEach((h) =>
          h({
            event: 'job.finished',
            data: { id: 'job_1', status: 'done', error: '', result: null },
          } as EngineEvent),
        ),
      );
      return { id: 'job_1', status: 'running' } as T;
    }
    if (method in answers) return answers[method] as T;
    throw new Error(`unexpected ${method}`);
  }
}

/** What the side panel found beyond the hook's notes, and Claude's verdict. */
interface Look {
  readonly found?: readonly string[];
  readonly verdict?: HookVerdict;
}

const REVIEW: Look = { verdict: 'review' };

async function setup(engine: FakeEngine, look: Look = {}) {
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(HookFixPanel);
  fixture.componentRef.setInput('hook', hook({ id: 'f#PreToolUse#0#0', version: 'v1' }));
  fixture.componentRef.setInput('found', look.found ?? []);
  fixture.componentRef.setInput('verdict', look.verdict ?? '');
  const emitted: HookFixDone[] = [];
  fixture.componentInstance.changed.subscribe((d) => emitted.push(d));
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    for (let i = 0; i < 4; i++) {
      await new Promise((r) => setTimeout(r));
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  const text = () => el().textContent!.replace(/\s+/g, ' ').trim();
  const button = (label: string) =>
    [...el().querySelectorAll<HTMLButtonElement>('button')].find(
      (b) => b.textContent!.trim() === label,
    );
  const called = (method: string) => engine.calls.filter((c) => c.method === method);
  await settle();
  return { fixture, el, settle, text, button, called, emitted };
}

describe('HookFixPanel', () => {
  afterEach(() => vi.restoreAllMocks());

  it('should show nothing for a hook with no fix and nothing worth a look', async () => {
    const { el } = await setup(new FakeEngine());
    expect(el().querySelector('section')).toBeNull();
  });

  it('should list each free fix with what it changes, all chosen at first', async () => {
    const engine = new FakeEngine();
    engine.offer = offerOf({ fixes: [ruleFix(), timeoutFix()] });
    const { el, text } = await setup(engine);
    expect(text()).toContain('Match Write, and run only when the rule Write(*.cs) fits.');
    expect(text()).toContain('Set its timeout to 60 seconds.');
    expect(text()).toContain('Also for Edit (Edit(*.cs))');
    const boxes = [...el().querySelectorAll<HTMLInputElement>('input[type=checkbox]')];
    expect(boxes.map((b) => b.checked)).toEqual([true, true, true]);
  });

  it('should send only the chosen fixes, and whether to run after Edit too, when showing the change', async () => {
    const engine = new FakeEngine();
    engine.offer = offerOf({ fixes: [ruleFix(), timeoutFix()] });
    const { el, settle, button, called, text } = await setup(engine);
    const timeoutBox = el().querySelector<HTMLInputElement>(
      '[data-fix="ms_timeout"] input[type=checkbox]',
    )!;
    timeoutBox.click();
    el().querySelector<HTMLInputElement>('.also input')!.click();
    await settle();
    button('Show the change')!.click();
    await settle();
    expect(called('hooks.fix_preview')[0].params).toEqual({
      id: 'f#PreToolUse#0#0',
      version: 'v1',
      codes: ['matcher_rule'],
      options: { also: false },
    });
    expect(text()).toContain('BEFORE');
    expect(text()).toContain('AFTER');
  });

  it('should not run the hook unless the person agrees first', async () => {
    const engine = new FakeEngine();
    engine.offer = offerOf({ fixes: [timeoutFix()] });
    const { settle, button, called, text } = await setup(engine);
    vi.spyOn(window, 'confirm').mockReturnValue(false);
    button('Try it')!.click();
    await settle();
    expect(called('hooks.fix_try')).toEqual([]);

    vi.spyOn(window, 'confirm').mockReturnValue(true);
    button('Try it')!.click();
    await settle();
    expect(called('hooks.fix_try')[0].params['codes']).toEqual(['ms_timeout']);
    expect(text()).toContain('finished without errors, and changed a made-up sample.cs');
  });

  it('should hand the applied fix to the page for its Undo bar, with no script change', async () => {
    const engine = new FakeEngine();
    engine.offer = offerOf({ fixes: [timeoutFix()] });
    const { settle, button, called, emitted } = await setup(engine);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    button('Apply')!.click();
    await settle();
    expect(called('hooks.fix_apply')).toHaveLength(1);
    expect(emitted).toEqual([
      { change_id: 'sw_1', text: 'Fixed a PreToolUse hook', script_change_id: null },
    ]);
  });

  it('should show a fix it may not make as advice, with why, and no buttons', async () => {
    const engine = new FakeEngine();
    engine.offer = offerOf({
      fixable: false,
      why_not: 'It comes from a plugin, and an update would undo the change.',
      fixes: [timeoutFix()],
    });
    const { el, text, button } = await setup(engine);
    expect(text()).toContain('It comes from a plugin, and an update would undo the change.');
    expect(text()).toContain('Set its timeout to 60 seconds.');
    expect(el().querySelector('input[type=checkbox]')).toBeNull();
    expect(button('Apply')).toBeUndefined();
  });

  it('should offer Claude only for a hook that needs a look, and ask only once agreed', async () => {
    const engine = new FakeEngine();
    engine.claude = claudeOf({ can_ask: true, why_not: '' });
    engine.answered = claudeOf({ proposal: proposalOf() });
    const { settle, button, called, text } = await setup(engine, REVIEW);
    const ask = button('Fix with Claude')!;
    expect(text()).toContain('about $0.10');
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    ask.click();
    await settle();
    expect(called('hooks.fix_claude_ask')).toEqual([]);

    vi.spyOn(window, 'confirm').mockReturnValue(true);
    ask.click();
    await settle();
    expect(called('hooks.fix_claude_ask').map((c) => c.params)).toEqual([
      { id: 'f#PreToolUse#0#0', model: 'claude-opus-5-5' },
    ]);
    expect(confirm.mock.calls[0][0]).toContain('about $0.10');
    expect(text()).toContain('It now reads the file from its input.');
    expect(text()).toContain('Claude’s fix cost $0.080.');
  });

  it('should not offer Claude when the free fixes cover everything found', async () => {
    const engine = new FakeEngine();
    engine.offer = offerOf({ fixes: [ruleFix()] });
    engine.claude = claudeOf({ can_ask: true, why_not: '' });
    const { button } = await setup(engine, { found: ['matcher_rule'] });
    expect(button('Apply')).toBeDefined();
    expect(button('Fix with Claude')).toBeUndefined();
  });

  it('should offer Claude for something found that no free fix covers', async () => {
    const engine = new FakeEngine();
    engine.offer = offerOf({ fixes: [timeoutFix()] });
    engine.claude = claudeOf({ can_ask: true, why_not: '' });
    const { button } = await setup(engine, { found: ['ms_timeout', 'missing_path'] });
    expect(button('Fix with Claude')).toBeDefined();
  });

  it('should not offer Claude for a hook Claude thinks isn’t needed: that one is turned off', async () => {
    const engine = new FakeEngine();
    engine.claude = claudeOf({ can_ask: true, why_not: '' });
    const { el } = await setup(engine, { verdict: 'not_needed' });
    expect(el().querySelector('section')).toBeNull();
  });

  it('should say why Claude’s last fix was refused', async () => {
    const engine = new FakeEngine();
    engine.claude = claudeOf({
      can_ask: true,
      refused: 'Claude’s fix was refused: it adds a web address.',
    });
    const { text } = await setup(engine, REVIEW);
    expect(text()).toContain('Claude’s fix was refused: it adds a web address.');
  });

  it('should not try Claude’s fix when its script changes, and say why', async () => {
    const engine = new FakeEngine();
    engine.claude = claudeOf({
      proposal: proposalOf({
        can_try: false,
        try_note: 'It changes the hook’s script, so it isn’t tried before you apply it.',
        script: { name: 'fmt.ps1', before: 'a', after: 'b', diff: '-a\n+b' },
      }),
    });
    const { button, text } = await setup(engine, REVIEW);
    expect(button('Try it')).toBeUndefined();
    expect(text()).toContain('so it isn’t tried before you apply it');
    expect(text()).toContain('Its script, fmt.ps1, line by line');
  });

  it('should hand both changes of Claude’s fix to the page, so Undo can put both back', async () => {
    const engine = new FakeEngine();
    engine.claude = claudeOf({ proposal: proposalOf() });
    const { settle, button, called, emitted } = await setup(engine, REVIEW);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    button('Apply Claude’s fix')!.click();
    await settle();
    expect(called('hooks.fix_claude_apply')[0].params).toEqual({
      id: 'f#PreToolUse#0#0',
      version: 'v1',
    });
    expect(emitted).toEqual([
      { change_id: 'sw_2', script_change_id: 'fc_1', text: 'Fixed a PreToolUse hook' },
    ]);
  });

  it('should say there is nothing to fix, with nothing to apply, when Claude’s answer changes nothing', async () => {
    const engine = new FakeEngine();
    engine.claude = claudeOf({
      proposal: proposalOf({
        changes: false,
        why: 'No change was needed.',
        after: 'SAME',
        before: 'SAME',
      }),
    });
    const { button, text } = await setup(engine, REVIEW);
    expect(text()).toContain('Claude found nothing to change');
    expect(text()).toContain('No change was needed.');
    expect(text()).toContain('press Keep on its card in Review');
    expect(text()).toContain('Claude’s answer cost $0.080.');
    expect(text()).not.toContain('SAME');
    expect(button('Apply Claude’s fix')).toBeUndefined();
    expect(button('Try it')).toBeUndefined();
  });

  it('should try Claude’s fix as Claude proposed it', async () => {
    const engine = new FakeEngine();
    engine.claude = claudeOf({ proposal: proposalOf() });
    const { settle, button, called } = await setup(engine, REVIEW);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    button('Try it')!.click();
    await settle();
    expect(called('hooks.fix_try')[0].params['codes']).toEqual(['claude']);
  });
});
