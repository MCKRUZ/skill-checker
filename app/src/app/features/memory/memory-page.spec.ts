import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { MemoryList } from '../../core/memory-models';
import { EngineEvent } from '../../core/models';
import { memory } from './memory-words.spec';
import { MemoryPage } from './memory-page';

const MINE = 'C:\\Users\\u\\.claude\\CLAUDE.md';
const STYLE = 'C:\\Users\\u\\.claude\\rules\\style.md';
const POLICY = 'C:\\Program Files\\ClaudeCode\\CLAUDE.md';

function list(): MemoryList {
  return {
    items: [
      memory({
        file: MINE,
        lines: 250,
        imports: [{ path: 'docs/gone.md', found: false, backslash: false }],
      }),
      memory({ kind: 'rule', name: 'style.md', file: STYLE, paths: ['**/*.ts'] }),
      memory({ scope: 'managed', file: POLICY, editable: false }),
    ],
    aside: [],
    folder: 'C:\\Users\\u\\.claude',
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
    if (method === 'memory.list') return Promise.resolve(list() as T);
    if (method === 'memory.get') {
      return Promise.resolve({ text: '# Mine\n', version: 'v1', history: [] } as T);
    }
    if (method === 'memory.save' && this.failSave) return Promise.reject(new Error(this.failSave));
    return Promise.resolve({ id: 'fc_1' } as T);
  }
}

async function setup(engine = new FakeEngine()) {
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: engine }],
  });
  const fixture = TestBed.createComponent(MemoryPage);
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
  const detail = () => el().querySelector('.detail')!.textContent!.replace(/\s+/g, ' ');
  const choose = async (file: string) => {
    el()
      .querySelector<HTMLButtonElement>(`[data-ref="${CSS.escape(file)}"]`)!
      .click();
    await settle();
  };
  await settle();
  return { el, settle, button, detail, choose, engine };
}

describe('MemoryPage', () => {
  afterEach(() => vi.restoreAllMocks());

  it('should group files by whose they are and open the first with its size and imports', async () => {
    const { el, detail } = await setup();
    const bands = [...el().querySelectorAll('.group-head .title')].map((t) =>
      t.textContent!.trim(),
    );
    expect(bands).toEqual(['Yours', 'From your organization']);
    expect(detail()).toContain('the docs suggest keeping a CLAUDE.md under 200');
    expect(detail()).toContain('@docs/gone.md (not there)');
  });

  it('should show which files a rule loads for', async () => {
    const { detail, choose } = await setup();
    await choose(STYLE);
    expect(detail()).toContain('Only when Claude reads or edits files that match:');
    expect(detail()).toContain('**/*.ts');
  });

  it('should only show your organization’s file', async () => {
    const { detail, choose, button, engine } = await setup();
    await choose(POLICY);
    expect(detail()).toContain('Set by your organization');
    expect(button('Edit')).toBeUndefined();
    expect(engine.calls.some((c) => c.method === 'memory.get' && c.params['file'] === POLICY)).toBe(
      false,
    );
  });

  it('should save through the engine with the version it read, and keep the text when that fails', async () => {
    const engine = new FakeEngine();
    engine.failSave = 'It was changed outside skillcheck';
    const { el, settle, button } = await setup(engine);
    button('Edit')!.click();
    await settle();
    const editor = el().querySelector<HTMLTextAreaElement>('#memory-editor')!;
    editor.value = '# Mine, better\n';
    editor.dispatchEvent(new Event('input'));
    await settle();
    button('Save')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'memory.save')!.params).toEqual({
      file: MINE,
      text: '# Mine, better\n',
      version: 'v1',
    });
    expect(el().querySelector('[role="alert"]')!.textContent).toContain(
      'changed outside skillcheck',
    );
    expect(el().querySelector<HTMLTextAreaElement>('#memory-editor')!.value).toBe(
      '# Mine, better\n',
    );
  });

  it('should set a file aside only after asking, and offer Undo', async () => {
    const { el, settle, button, engine } = await setup();
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    button('Set aside')!.click();
    await settle();
    expect(engine.calls.some((c) => c.method === 'memory.aside')).toBe(false);
    ask.mockReturnValue(true);
    button('Set aside')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'memory.aside')!.params).toEqual({
      file: MINE,
      version: 'v1',
    });
    expect(el().querySelector('.undo-bar')!.textContent).toContain('Set CLAUDE.md aside');
  });
});
