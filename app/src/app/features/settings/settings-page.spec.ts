import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { Settings } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { claudeModels } from '../../shared/claude-models.testing';
import { SettingsPage } from './settings-page';

/** Stands in for the engine: keeps the settings, and saves changes the way settings.update does. */
class FakeEngine {
  readonly saved: Partial<Settings>[] = [];
  private settings = { setup_off: [], retired_tools: ['Bifrost'] } as unknown as Settings;
  on(): () => void {
    return () => undefined;
  }
  /** The model choices, each action's current one read from the saved settings as the engine does. */
  private models() {
    const view = claudeModels();
    const saved = this.settings as unknown as Record<string, string | undefined>;
    return {
      ...view,
      features: [
        ...view.features,
        {
          ...view.features[0],
          key: 'second_look',
          label: 'Second look',
          starts: 'auto',
          setting: 'model_second_look',
        },
      ].map((f) => ({
        ...f,
        current: saved[f.setting] ?? f.current,
        ...(f.key === 'test_skill' ? { never: ['claude-haiku-5-5'], never_why: 'its judge is Haiku' } : {}),
      })),
    };
  }
  readonly calls: string[] = [];
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    if (method === 'settings.update') {
      const changes = params['changes'] as Partial<Settings>;
      this.saved.push(changes);
      this.settings = { ...this.settings, ...changes };
    }
    const replies: Record<string, unknown> = {
      'settings.get': this.settings,
      'settings.update': this.settings,
      'setup.checks': [],
      'app.info': { home: '' },
      'jobs.list': [],
      'claude.models': this.models(),
      'claude.check_prices': {
        differ: [],
        new_on_page: ['claude-opus-5-6'],
        gone_from_page: [],
        prices_as_of: '2026-12-16',
        page: 'https://platform.claude.com/docs/en/about-claude/pricing.md',
      },
    };
    this.calls.push(method);
    return Promise.resolve((replies[method] ?? null) as T);
  }
}

async function setup() {
  const engine = new FakeEngine();
  TestBed.configureTestingModule({
    providers: [
      { provide: Engine, useValue: engine },
      { provide: Notifier, useValue: { error: () => undefined } },
    ],
  });
  const fixture = TestBed.createComponent(SettingsPage);
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await fixture.whenStable();
      await new Promise((r) => setTimeout(r));
      fixture.detectChanges();
    }
  };
  await settle();
  const el = fixture.nativeElement as HTMLElement;
  const names = () => [...el.querySelectorAll('.retired .mono')].map((n) => n.textContent!.trim());
  return { engine, el, names, settle };
}

describe('the retired tools list in Settings', () => {
  it('should add each name typed, split on commas, after the ones already there', async () => {
    const { engine, el, names, settle } = await setup();
    expect(names()).toEqual(['Bifrost']);
    const input = el.querySelector<HTMLInputElement>('.add-retired input')!;
    input.value = ' sequential_thinking , ,old-gateway';
    el.querySelector<HTMLFormElement>('.add-retired')!.dispatchEvent(new Event('submit'));
    await settle();
    expect(engine.saved).toEqual([
      { retired_tools: ['Bifrost', 'sequential_thinking', 'old-gateway'] },
    ]);
    expect(names()).toEqual(['Bifrost', 'sequential_thinking', 'old-gateway']);
    expect(input.value).toBe('');
  });

  it('should save nothing when only blanks are typed', async () => {
    const { engine, el } = await setup();
    el.querySelector<HTMLInputElement>('.add-retired input')!.value = ' , ';
    el.querySelector<HTMLFormElement>('.add-retired')!.dispatchEvent(new Event('submit'));
    expect(engine.saved).toEqual([]);
  });

  it('should remove a name with its own button', async () => {
    const { engine, el, names, settle } = await setup();
    el.querySelector<HTMLButtonElement>('[aria-label="Remove Bifrost"]')!.click();
    await settle();
    expect(engine.saved).toEqual([{ retired_tools: [] }]);
    expect(names()).toEqual([]);
  });
});

describe('the matched task variants option in Settings', () => {
  it('should start off and save the choice when switched on', async () => {
    const { engine, el, settle } = await setup();
    const box = el.querySelector<HTMLInputElement>('input[name="matched_tasks"]')!;
    expect(box.checked).toBe(false);
    box.checked = true;
    box.dispatchEvent(new Event('change'));
    await settle();
    expect(engine.saved).toEqual([{ matched_tasks: true }]);
  });
});

describe('the Claude models section in Settings', () => {
  it('should list the buttons and what runs on its own apart, each at its current model', async () => {
    const { el } = await setup();
    const card = [...el.querySelectorAll('section')].find((c) => c.querySelector('h2')?.textContent === 'Claude models')!;
    expect([...card.querySelectorAll('h3')].map((h) => h.textContent)).toEqual(['When you click', 'On its own']);
    const selects = [...card.querySelectorAll('select')] as HTMLSelectElement[];
    expect(selects.map((s) => s.value)).toEqual([
      'claude-haiku-5-5',
      'claude-opus-5-5',
      '',
      'claude-opus-5-5',
      'claude-opus-5-5',
      'claude-opus-5-5',
      'claude-haiku-5-5',
    ]);
    expect(selects[0].options[1].textContent?.trim()).toBe('Opus 5.5 · $4 in / $20 out');
    expect(selects[2].options[0].textContent?.trim()).toBe('Claude Code’s default');
    expect(card.textContent).toContain('Haiku 5.5 isn’t offered here: its judge is Haiku.');
  });

  it('should save a changed model under its own setting and show it after', async () => {
    const { engine, el, settle } = await setup();
    const select = el.querySelector('section select') as HTMLSelectElement;
    select.value = 'claude-fable-5-2';
    select.dispatchEvent(new Event('change'));
    await settle();
    expect(engine.saved).toEqual([{ model_explain_hook: 'claude-fable-5-2' }]);
    expect((el.querySelector('section select') as HTMLSelectElement).value).toBe('claude-fable-5-2');
  });
});

describe('the Prices section in Settings', () => {
  it('should check prices only when asked, and list what the check found', async () => {
    const { engine, el, settle } = await setup();
    expect(engine.calls).not.toContain('claude.check_prices');
    const card = [...el.querySelectorAll('section')].find((c) => c.querySelector('h2')?.textContent === 'Prices')!;
    card.querySelector<HTMLButtonElement>('button')!.click();
    await settle();
    expect(engine.calls).toContain('claude.check_prices');
    const lines = [...card.querySelectorAll('.price-lines li')].map((l) => l.textContent!.trim());
    expect(lines[0]).toContain('Opus 5.6');
    expect(lines.at(-1)).toContain('Nothing was changed');
  });
});
