import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { Settings } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SettingsPage } from './settings-page';

/** Stands in for the engine: keeps the settings, and saves changes the way settings.update does. */
class FakeEngine {
  readonly saved: Partial<Settings>[] = [];
  private settings = { setup_off: [], retired_tools: ['Bifrost'] } as unknown as Settings;
  on(): () => void {
    return () => undefined;
  }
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
    };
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
