import { TestBed } from '@angular/core/testing';
import { describe, expect, it } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { BoxStatus } from '../../core/trial-models';
import { MakeForm } from './make-form';

/** Stands in for the engine: one ready maker, a sealed box in the state given, every call recorded. */
class FakeEngine {
  calls: [string, Record<string, unknown>][] = [];
  constructor(private readonly box: BoxStatus) {}
  on(_handler: (e: EngineEvent) => void): () => void {
    return () => undefined;
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls = [...this.calls, [method, params]];
    if (method === 'makers.list')
      return Promise.resolve([{ id: 'claude', display: 'Claude', ready: true, why_not: '' }] as T);
    if (method === 'box.status') return Promise.resolve(this.box as T);
    if (method === 'jobs.list') return Promise.resolve([] as T);
    if (method === 'make.create') return Promise.resolve({ id: 'j1' } as T);
    return Promise.resolve(null as T);
  }
  params(method: string): Record<string, unknown>[] {
    return this.calls.filter(([m]) => m === method).map(([, p]) => p);
  }
}

const READY: BoxStatus = { ready: true, why: '', can_build: false };
const NO_DOCKER: BoxStatus = { ready: false, why: 'Docker is not running', can_build: false };

async function setup(box: BoxStatus) {
  const engine = new FakeEngine(box);
  TestBed.configureTestingModule({ providers: [{ provide: Engine, useValue: engine }] });
  const fixture = TestBed.createComponent(MakeForm);
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await new Promise((r) => setTimeout(r));
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  const type = (selector: string, text: string) => {
    const box = el().querySelector<HTMLInputElement | HTMLTextAreaElement>(selector)!;
    box.value = text;
    box.dispatchEvent(new Event('input'));
  };
  const option = () => el().querySelector<HTMLInputElement>('input[name=learn_first]')!;
  const submit = async () => {
    type('input[placeholder="csv-to-table"]', 'csv-to-table');
    type('textarea', 'Turn CSV files into Markdown tables when someone pastes CSV.');
    await settle();
    el().querySelector('form')!.dispatchEvent(new Event('submit'));
    await settle();
  };
  await settle();
  return { engine, el, settle, option, submit };
}

describe('MakeForm, first seeing where Claude Code fails without the skill', () => {
  it('should leave the option off, so a plain write costs nothing extra', async () => {
    const { engine, option, submit } = await setup(READY);
    expect(option().checked).toBe(false);
    await submit();
    expect(engine.params('make.create')[0]['learn_first']).toBe(false);
  });

  it('should ask the engine to try the practice tasks first when the option is on', async () => {
    const { engine, option, settle, submit } = await setup(READY);
    option().click();
    await settle();
    await submit();
    expect(engine.params('make.create')[0]['learn_first']).toBe(true);
  });

  it('should say what the option costs and that it needs the sealed box', async () => {
    const { el } = await setup(READY);
    const words = el().querySelector('#learn-first-help')!.textContent!;
    expect(words).toContain('sealed box');
    expect(words).toContain('spending limit');
  });

  it('should not offer the option while the sealed box cannot run, and say why', async () => {
    const { engine, el, option, submit } = await setup(NO_DOCKER);
    expect(option().disabled).toBe(true);
    expect(el().textContent).toContain('Docker is not running');
    await submit();
    expect(engine.params('make.create')[0]['learn_first']).toBe(false);
  });
});
