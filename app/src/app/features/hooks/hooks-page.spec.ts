import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { HookList } from '../../core/hook-models';
import { EngineEvent } from '../../core/models';
import { hook, hookList } from './hook-words.spec';
import { HooksPage } from './hooks-page';

function list(over: Partial<HookList> = {}): HookList {
  return hookList({
    hooks: [
      hook({ id: 'stop', event: 'Stop', matcher: '', command: 'node notify.js', timeout: 10 }),
      hook({ id: 'guard', command: 'node guard.js' }),
      hook({
        id: 'secret',
        event: 'SessionStart',
        matcher: '',
        command: 'curl -H "Authorization: Bearer ••••"',
        editable: false,
        notes: [
          { level: 'problem', code: 'secret_in_command', text: 'A key is written in its command.' },
        ],
      }),
      hook({
        id: 'fmt',
        event: 'PostToolUse',
        matcher: '*',
        scope: 'plugin',
        plugin: 'fmt@m',
        plugin_on: false,
        editable: false,
        can_turn_off: false,
        command: '${CLAUDE_PLUGIN_ROOT}/fmt.sh',
      }),
    ],
    ...over,
  });
}

class FakeEngine {
  readonly calls: { method: string; params: Record<string, unknown> }[] = [];
  fail = '';
  reply: HookList = list();
  on(_handler: (e: EngineEvent) => void): () => void {
    return () => undefined;
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    if (method === 'hooks.list') return Promise.resolve(this.reply as T);
    if (method === this.fail)
      return Promise.reject(new Error('That hook was changed outside skillcheck'));
    return Promise.resolve({ change_id: 'sw_1', text: 'Done it' } as T);
  }
}

async function setup(engine = new FakeEngine()) {
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: engine }],
  });
  const fixture = TestBed.createComponent(HooksPage);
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
  const rowButton = (id: string) => el().querySelector<HTMLButtonElement>(`[data-ref="${id}"]`)!;
  const detail = () => el().querySelector('.detail')!.textContent!.replace(/\s+/g, ' ');
  await settle();
  return { el, settle, button, rowButton, detail, engine };
}

describe('HooksPage', () => {
  afterEach(() => vi.restoreAllMocks());

  it('should group hooks by whose they are, in the order their moments come, and open the first', async () => {
    const { el, detail } = await setup();
    const bands = [...el().querySelectorAll('.group-head .title')].map((t) =>
      t.textContent!.trim(),
    );
    expect(bands).toEqual(['Yours', 'From plugins']);
    const rows = [...el().querySelectorAll('[data-ref]')].map((r) => r.getAttribute('data-ref'));
    expect(rows).toEqual(['secret', 'guard', 'stop', 'fmt']);
    expect(detail()).toContain('When a session starts');
    expect(detail()).toContain('A key is written in its command.');
    expect(detail()).toContain('Its command holds a key, so it isn’t edited here.');
  });

  it('should show a plugin’s hook without changing it', async () => {
    const { rowButton, settle, detail, button } = await setup();
    rowButton('fmt').click();
    await settle();
    expect(detail()).toContain('Plugin off');
    expect(detail()).toContain('Every tool');
    expect(button('Turn off')).toBeUndefined();
    expect(button('Edit')).toBeUndefined();
  });

  it('should edit a command and its time limit and offer Undo', async () => {
    const { rowButton, settle, el, button, engine } = await setup();
    rowButton('stop').click();
    await settle();
    button('Edit')!.click();
    await settle();
    const text = el().querySelector<HTMLTextAreaElement>('#hook-text')!;
    expect(text.value).toBe('node notify.js');
    text.value = 'node notify.js --quiet';
    text.dispatchEvent(new Event('input'));
    const timeout = el().querySelector<HTMLInputElement>('#hook-timeout')!;
    timeout.value = '';
    timeout.dispatchEvent(new Event('input'));
    await settle();
    button('Save')!.click();
    await settle();
    const edit = engine.calls.find((c) => c.method === 'hooks.edit')!;
    expect(edit.params).toEqual({
      file: 'C:/home/.claude/settings.json',
      event: 'Stop',
      group: 0,
      index: 0,
      version: 'v1',
      changes: { command: 'node notify.js --quiet', timeout: null },
    });
    expect(el().querySelector('.undo-bar')!.textContent).toContain('Done it');
    button('Undo')!.click();
    await settle();
    expect(engine.calls.at(-2)).toEqual({ method: 'hooks.undo', params: { change_id: 'sw_1' } });
  });

  it('should refuse a time limit it can’t use without calling the engine', async () => {
    const { rowButton, settle, el, button, engine } = await setup();
    rowButton('guard').click();
    await settle();
    button('Edit')!.click();
    await settle();
    const timeout = el().querySelector<HTMLInputElement>('#hook-timeout')!;
    timeout.value = '0';
    timeout.dispatchEvent(new Event('input'));
    await settle();
    button('Save')!.click();
    await settle();
    expect(el().querySelector('[role="alert"]')!.textContent).toContain('1 to 3600');
    expect(engine.calls.some((c) => c.method === 'hooks.edit')).toBe(false);
  });

  it('should keep the edit when the engine refuses it', async () => {
    const engine = new FakeEngine();
    engine.fail = 'hooks.edit';
    const { rowButton, settle, el, button } = await setup(engine);
    rowButton('guard').click();
    await settle();
    button('Edit')!.click();
    await settle();
    const text = el().querySelector<HTMLTextAreaElement>('#hook-text')!;
    text.value = 'node guard.js --strict';
    text.dispatchEvent(new Event('input'));
    await settle();
    button('Save')!.click();
    await settle();
    expect(el().querySelector('[role="alert"]')!.textContent).toContain(
      'changed outside skillcheck',
    );
    expect(el().querySelector<HTMLTextAreaElement>('#hook-text')!.value).toBe(
      'node guard.js --strict',
    );
  });

  it('should turn a hook off only after asking, and put a turned-off one back', async () => {
    const engine = new FakeEngine();
    engine.reply = list({
      aside: [
        {
          id: 'ha_1',
          event: 'Stop',
          matcher: '',
          file: 'C:/s.json',
          type: 'command',
          text: 'old.sh',
          at: '2026-12-16T10:00:00Z',
        },
      ],
    });
    const { settle, button } = await setup(engine);
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    button('Turn off')!.click();
    await settle();
    expect(ask).toHaveBeenCalled();
    expect(engine.calls.some((c) => c.method === 'hooks.turn_off')).toBe(false);
    ask.mockReturnValue(true);
    button('Turn off')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'hooks.turn_off')!.params['event']).toBe(
      'SessionStart',
    );
    button('Put back')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'hooks.put_back')!.params).toEqual({
      aside_id: 'ha_1',
    });
  });

  it('should say when a setting switches every hook off', async () => {
    const engine = new FakeEngine();
    engine.reply = list({ disabled_by: [{ file: 'f', scope: 'user', project_name: '' }] });
    const { el, detail } = await setup(engine);
    expect(el().querySelector('.banner')!.textContent).toContain('disableAllHooks');
    expect(detail()).toContain('Off: all hooks are off');
  });
});
