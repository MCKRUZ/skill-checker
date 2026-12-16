import { TestBed } from '@angular/core/testing';
import { ActivatedRoute, provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { PartList } from '../../core/part-models';
import { part } from './part-words.spec';
import { PartsPage } from './parts-page';

const PLANNER = 'C:\\Users\\u\\.claude\\agents\\planner.md';

function list(): PartList {
  return {
    items: [
      part('planner', { file: PLANNER, fields: { model: 'sonnet' } }),
      part('reviewer', {
        scope: 'project',
        project: 'C:\\p',
        project_name: 'billing',
        file: 'C:\\p\\.claude\\agents\\reviewer.md',
      }),
      part('p1:security', {
        scope: 'plugin',
        plugin: 'p1@m',
        plugin_on: true,
        editable: false,
        file: 'C:\\plugins\\p1\\agents\\security.md',
      }),
    ],
    aside: [],
    folder: 'C:\\Users\\u\\.claude\\agents',
  };
}

class FakeEngine {
  readonly calls: { method: string; params: Record<string, unknown> }[] = [];
  failSave = '';
  on(_handler: (e: EngineEvent) => void): () => void {
    return () => undefined;
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    if (method === 'parts.list') return Promise.resolve(list() as T);
    if (method === 'parts.get') {
      return Promise.resolve({
        text: '---\nname: planner\n---\nPlan.\n',
        version: 'v1',
        history: [],
      } as T);
    }
    if (method === 'parts.save' && this.failSave) return Promise.reject(new Error(this.failSave));
    return Promise.resolve({ id: 'fc_1' } as T);
  }
}

async function setup() {
  const engine = new FakeEngine();
  TestBed.configureTestingModule({
    providers: [
      provideRouter([]),
      { provide: Engine, useValue: engine },
      { provide: ActivatedRoute, useValue: { snapshot: { data: { kind: 'agents' } } } },
    ],
  });
  const fixture = TestBed.createComponent(PartsPage);
  const el = () => fixture.nativeElement as HTMLElement;
  const settle = async () => {
    for (let i = 0; i < 3; i++) {
      await new Promise((r) => setTimeout(r));
      await fixture.whenStable();
      fixture.detectChanges();
    }
  };
  const button = (text: string) =>
    [...el().querySelectorAll<HTMLButtonElement>('button')].find(
      (b) => b.textContent!.trim() === text,
    );
  await settle();
  return { el, settle, button, engine };
}

describe('PartsPage', () => {
  afterEach(() => vi.restoreAllMocks());

  it('should group agents by whose they are and open the first one', async () => {
    const { el } = await setup();
    const bands = [...el().querySelectorAll('.group-head .title')].map((t) =>
      t.textContent!.trim(),
    );
    expect(bands).toEqual(['Yours', 'In projects', 'From plugins']);
    expect(el().querySelector('.page-head')!.textContent).toContain(
      'You have 1 agent of your own, 1 project has its own, and plugins bring 1.',
    );
    expect(el().querySelector('.detail h2')!.textContent!.trim()).toBe('planner');
    expect(el().querySelector('.facts')!.textContent).toContain('sonnet');
  });

  it('should save an edit with the version it was opened at', async () => {
    const { el, settle, button, engine } = await setup();
    button('Edit')!.click();
    await settle();
    const editor = el().querySelector<HTMLTextAreaElement>('textarea')!;
    editor.value = '---\nname: planner\n---\nPlan better.\n';
    editor.dispatchEvent(new Event('input'));
    await settle();
    button('Save')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'parts.save')!.params).toEqual({
      kind: 'agents',
      file: PLANNER,
      text: '---\nname: planner\n---\nPlan better.\n',
      version: 'v1',
    });
    expect(el().querySelector('.undo-bar')!.textContent).toContain('Saved planner');
    expect(el().querySelector('textarea')).toBeNull();
  });

  it('should keep the text and say why when a save is refused', async () => {
    const { el, settle, button, engine } = await setup();
    engine.failSave = 'Not saved: It has no description, so Claude Code won’t load it as an agent.';
    button('Edit')!.click();
    await settle();
    const editor = el().querySelector<HTMLTextAreaElement>('textarea')!;
    editor.value = '---\nname: planner\n---\n';
    editor.dispatchEvent(new Event('input'));
    await settle();
    button('Save')!.click();
    await settle();
    expect(el().querySelector('[role="alert"]')!.textContent).toContain('It has no description');
    expect(el().querySelector<HTMLTextAreaElement>('textarea')!.value).toBe(
      '---\nname: planner\n---\n',
    );
  });

  it('should set a file aside after asking, and undo it from the bar', async () => {
    const { el, settle, button, engine } = await setup();
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    button('Set aside')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'parts.aside')!.params).toEqual({
      kind: 'agents',
      file: PLANNER,
      version: 'v1',
    });
    el().querySelector<HTMLButtonElement>('.undo-bar button')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'parts.undo')!.params).toEqual({
      change_id: 'fc_1',
    });
  });

  it('should only show a plugin’s file', async () => {
    const { el, settle, engine } = await setup();
    el()
      .querySelector<HTMLButtonElement>(
        '[data-ref="C:\\\\plugins\\\\p1\\\\agents\\\\security.md"]',
      )!
      .click();
    await settle();
    expect(el().querySelector('.detail')!.textContent).toContain('A plugin’s own file');
    expect([...el().querySelectorAll('.detail button')].map((b) => b.textContent!.trim())).toEqual(
      [],
    );
    expect(engine.calls.filter((c) => c.method === 'parts.get').length).toBe(1);
  });
});
