import { Component, signal } from '@angular/core';
import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';
import { costWords, estimateUsd } from '../core/claude-model-models';
import { Engine } from '../core/engine';
import { ClaudeButton } from './claude-button';
import { claudeModels } from './claude-models.testing';

class FakeEngine {
  calls = 0;
  on(): () => void {
    return () => undefined;
  }
  call<T>(): Promise<T> {
    this.calls++;
    return Promise.resolve(claudeModels() as T);
  }
}

@Component({
  imports: [ClaudeButton],
  template: `<sc-claude-button
    [feature]="feature()"
    label="Explain"
    [estimate]="estimate"
    (run)="ran.push($event)"
  />`,
})
class Host {
  readonly feature = signal('explain_hook');
  readonly ran: string[] = [];
  readonly estimate = (model: string) =>
    estimateUsd(
      claudeModels().models.find((m) => m.id === model),
      40_000,
      2000,
    );
}

async function setup() {
  const engine = new FakeEngine();
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(Host);
  fixture.detectChanges();
  await fixture.whenStable();
  fixture.detectChanges();
  const el = fixture.nativeElement as HTMLElement;
  return { fixture, engine, el, host: fixture.componentInstance };
}

describe('ClaudeButton', () => {
  it('should start at the setting and send it when pressed, with its cost', async () => {
    const { el, host } = await setup();
    const select = el.querySelector('select') as HTMLSelectElement;
    expect(select.value).toBe('claude-haiku-5-5');
    expect([...select.options].map((o) => o.textContent?.trim())).toEqual([
      'Fable 5.2',
      'Opus 5.5',
      'Haiku 5.5',
    ]);
    // 40,000 characters is 10,000 tokens: 10,000 × $1 + 2,000 × $5 per million.
    expect(el.querySelector('.cost')?.textContent?.trim()).toBe('about $0.02');
    (el.querySelector('button') as HTMLButtonElement).click();
    expect(host.ran).toEqual(['claude-haiku-5-5']);
  });

  it('should send the model picked for this press and show its cost', async () => {
    const { fixture, el, host } = await setup();
    const select = el.querySelector('select') as HTMLSelectElement;
    select.value = 'claude-fable-5-2';
    select.dispatchEvent(new Event('change'));
    fixture.detectChanges();
    expect(el.querySelector('.cost')?.textContent?.trim()).toBe('about $0.20');
    (el.querySelector('button') as HTMLButtonElement).click();
    expect(host.ran).toEqual(['claude-fable-5-2']);
  });

  it("should offer Claude Code's own default where the action allows it", async () => {
    const { fixture, el, host } = await setup();
    host.feature.set('make');
    fixture.detectChanges();
    const select = el.querySelector('select') as HTMLSelectElement;
    expect(select.options[0].textContent?.trim()).toBe('Claude Code’s default');
    expect(el.querySelector('.cost')).toBeNull();
    (el.querySelector('button') as HTMLButtonElement).click();
    expect(host.ran).toEqual(['']);
  });

  it('should read the choices from the engine once for every button', async () => {
    const { engine } = await setup();
    const second = TestBed.createComponent(Host);
    second.detectChanges();
    await second.whenStable();
    expect(engine.calls).toBe(1);
  });

  it('should word small costs plainly', () => {
    expect(costWords(0.004)).toBe('under $0.01');
    expect(costWords(null)).toBe('');
  });
});
