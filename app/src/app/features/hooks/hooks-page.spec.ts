import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { claudeModels } from '../../shared/claude-models.testing';
import { Engine } from '../../core/engine';
import { HookList } from '../../core/hook-models';
import { EngineEvent } from '../../core/models';
import { card } from './hook-board-words.spec';
import { detailOf } from './hook-detail-words.spec';
import { claudeOf, offerOf, proposalOf, timeoutFix } from './hook-fix-words.spec';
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
  /** Board cards say they can be fixed, and their hooks offer the free timeout fix. */
  fixable = false;
  claude = claudeOf();
  on(_handler: (e: EngineEvent) => void): () => void {
    return () => undefined;
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    if (method === 'claude.models') return Promise.resolve(claudeModels() as T);
    if (method === 'hooks.list') return Promise.resolve(this.reply as T);
    if (method === 'hooks.review') {
      const cards = this.reply.hooks.map((h) =>
        card({
          id: h.id,
          event: h.event,
          command: h.command,
          script: '',
          can_turn_off: h.can_turn_off,
          fix: this.fixable,
        }),
      );
      return Promise.resolve({ hooks: cards, logs_read: true } as T);
    }
    if (method === 'hooks.explain_status') {
      const s = {
        enabled: true,
        limit_usd: 10,
        spent_today_usd: 0,
        room_today: true,
        waiting: 0,
        job: null,
      };
      return Promise.resolve(s as T);
    }
    if (method === 'hooks.detail')
      return Promise.resolve(detailOf({ id: String(params['id']) }) as T);
    if (method === 'hooks.fixes') {
      const fixes = this.fixable ? [timeoutFix()] : [];
      return Promise.resolve(offerOf({ id: String(params['id']), fixes }) as T);
    }
    if (method === 'hooks.fix_claude') return Promise.resolve(this.claude as T);
    if (method === 'hooks.fix_claude_apply') {
      const done = { change_id: 'sw_2', script_change_id: 'fc_1', text: 'Fixed a Stop hook' };
      return Promise.resolve(done as T);
    }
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
  const rows = () =>
    [...el().querySelectorAll('button.row')].map((r) => r.getAttribute('data-ref'));
  const selected = () =>
    el().querySelector('button.row[aria-current="true"]')?.getAttribute('data-ref') ?? null;
  const search = async (text: string) => {
    const box = el().querySelector<HTMLInputElement>('input.search')!;
    box.value = text;
    box.dispatchEvent(new Event('input'));
    await settle();
  };
  await settle();
  return { el, settle, button, rowButton, detail, engine, rows, selected, search };
}

describe('HooksPage', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    localStorage.clear();
  });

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

  it('should say why a hook with its arguments listed apart is not edited here', async () => {
    const engine = new FakeEngine();
    engine.reply = list({
      hooks: [
        hook({
          id: 'gate',
          command: 'pwsh -File ${CLAUDE_PROJECT_DIR}/.claude/hooks/gate.ps1',
          editable: false,
          exec_form: true,
        }),
      ],
    });
    const { detail, button } = await setup(engine);
    expect(detail()).toContain(
      'It lists its program and arguments apart, so it isn’t edited here.',
    );
    expect(button('Edit')).toBeUndefined();
  });

  it('should lead each row with why the hook is there and keep its command in the side panel', async () => {
    const engine = new FakeEngine();
    const script = 'C:/h/.claude/hooks/guard.js';
    engine.reply = list({
      hooks: [
        hook({
          id: 'guard',
          command: `node ${script}`,
          purpose: 'Blocks risky pushes. It asks first.',
          purpose_from: 'script',
          script,
          family: 'Your hooks folder',
        }),
        hook({ id: 'bare', event: 'Stop', matcher: '', command: 'echo hi' }),
      ],
    });
    const { rowButton, settle, detail } = await setup(engine);
    const cell = (id: string) => rowButton(id).closest('td')!.textContent!.replace(/\s+/g, ' ');
    expect(rowButton('guard').textContent!.trim()).toBe('Blocks risky pushes.');
    expect(cell('guard')).toContain('guard.js');
    expect(cell('guard'), 'the raw command lives in the side panel').not.toContain('node C:/');
    expect(detail()).toContain('Why it’s here');
    expect(detail()).toContain('Blocks risky pushes. It asks first.');
    expect(detail()).toContain('From the note at the top of guard.js');
    expect(detail()).toContain(`node ${script}`);
    expect(cell('bare')).toContain('Nothing says why it’s here');
    rowButton('bare').click();
    await settle();
    expect(detail()).toContain('It runs a command directly, and nothing says why.');
  });

  it('should fold the tool limit, folder and place under what a hook is for when the table is narrow', async () => {
    class Narrow {
      constructor(private readonly report: ResizeObserverCallback) {}
      observe(): void {
        const entry = { contentRect: { width: 500 } } as ResizeObserverEntry;
        this.report([entry], this as unknown as ResizeObserver);
      }
      unobserve(): void {}
      disconnect(): void {}
    }
    vi.stubGlobal('ResizeObserver', Narrow);
    const engine = new FakeEngine();
    engine.reply = list({
      hooks: [hook({ id: 'guard', purpose: 'Blocks risky pushes.', family: 'quality-gates' })],
    });
    const { rowButton } = await setup(engine);
    const row = rowButton('guard').closest('tr')!.textContent!.replace(/\s+/g, ' ');
    expect(row).toContain('Bash · quality-gates · Yours, in every project');
    expect(row.split('Before Claude uses a tool').length - 1, 'its moment shows once').toBe(1);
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

  it('should sort by any column header, and the other way on the next click', async () => {
    const { el, rows, settle } = await setup();
    const head = (label: string) =>
      [...el().querySelectorAll<HTMLButtonElement>('thead button.sort')].find(
        (b) => b.textContent!.trim() === label,
      )!;
    const sortOf = (label: string) => head(label).closest('th')!.getAttribute('aria-sort');
    expect(sortOf('When it runs')).toBe('ascending');
    head('Runs').click();
    await settle();
    expect(sortOf('Runs')).toBe('descending');
    expect(rows(), 'a problem first, inside its group').toEqual(['secret', 'guard', 'stop', 'fmt']);
    head('When it runs').click();
    await settle();
    head('When it runs').click();
    await settle();
    expect(sortOf('When it runs')).toBe('descending');
    expect(rows(), 'groups stay; moments run backwards inside them').toEqual([
      'stop',
      'guard',
      'secret',
      'fmt',
    ]);
    for (const label of [
      'What it’s for',
      'When it runs',
      'Runs for',
      'Belongs to',
      'Where',
      'Runs',
    ])
      expect(head(label), `${label} can be sorted`).toBeTruthy();
    expect(el().querySelectorAll('thead th[aria-sort]').length).toBe(6);
  });

  it('should open the one chosen by click or arrow key', async () => {
    const { rowButton, settle, selected, detail } = await setup();
    expect(selected()).toBe('secret');
    rowButton('guard').click();
    await settle();
    expect(selected()).toBe('guard');
    rowButton('guard').dispatchEvent(
      new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }),
    );
    await settle();
    expect(selected()).toBe('stop');
    expect(detail()).toContain('When Claude finishes answering');
  });

  it('should keep an unsaved edit open when the person won’t drop it', async () => {
    const { rowButton, settle, selected, button, el } = await setup();
    rowButton('guard').click();
    await settle();
    button('Edit')!.click();
    await settle();
    const text = el().querySelector<HTMLTextAreaElement>('#hook-text')!;
    text.value = 'node guard.js --strict';
    text.dispatchEvent(new Event('input'));
    await settle();
    const ask = vi.spyOn(window, 'confirm').mockReturnValue(false);
    rowButton('stop').click();
    await settle();
    expect(ask).toHaveBeenCalled();
    expect(selected()).toBe('guard');
    expect(el().querySelector<HTMLTextAreaElement>('#hook-text')!.value).toBe(
      'node guard.js --strict',
    );
  });

  it('should keep the hook being edited open when the table shows another hook first', async () => {
    const { el, rows, settle, selected, button, search } = await setup();
    await search('guard');
    expect(selected()).toBe('guard');
    button('Edit')!.click();
    await settle();
    const text = el().querySelector<HTMLTextAreaElement>('#hook-text')!;
    text.value = 'changed';
    text.dispatchEvent(new Event('input'));
    await settle();
    await search('');
    expect(rows()[0]).toBe('secret');
    expect(selected()).toBe('guard');
    expect(el().querySelector<HTMLTextAreaElement>('#hook-text')!.value).toBe('changed');
  });

  it('should keep the hook being edited open when the search hides it', async () => {
    const { el, rows, settle, button, rowButton, search, detail } = await setup();
    rowButton('guard').click();
    await settle();
    button('Edit')!.click();
    await settle();
    const text = el().querySelector<HTMLTextAreaElement>('#hook-text')!;
    text.value = 'changed';
    text.dispatchEvent(new Event('input'));
    await settle();
    await search('stop');
    expect(rows()).toEqual(['stop']);
    expect(detail(), 'the pane stays on guard, so Save can’t write into stop').not.toContain(
      'When Claude finishes answering',
    );
    expect(el().querySelector<HTMLTextAreaElement>('#hook-text')!.value).toBe('changed');
  });

  it('should let a long tool list wrap at each bar, never inside a tool’s name', async () => {
    const engine = new FakeEngine();
    engine.reply = list({ hooks: [hook({ id: 'many', matcher: 'Edit|Write|MultiEdit' })] });
    const { el } = await setup(engine);
    const cell = el().querySelectorAll('sc-data-grid tbody tr.click td')[2];
    expect(cell.textContent!.trim()).toBe('Edit|Write|MultiEdit');
    expect(cell.querySelectorAll('wbr').length, 'a break point after each bar').toBe(2);
  });

  it('should say when the search finds nothing, and clear it', async () => {
    const { el, search, rows, button, settle } = await setup();
    await search('guard');
    expect(rows()).toEqual(['guard']);
    await search('nothing like it');
    expect(rows()).toEqual([]);
    expect(el().querySelector('sc-data-grid')!.textContent).toContain(
      'No hook matches “nothing like it”.',
    );
    button('Clear search')!.click();
    await settle();
    expect(rows()).toEqual(['secret', 'guard', 'stop', 'fmt']);
  });

  it('should list turned-off hooks when none runs', async () => {
    const engine = new FakeEngine();
    engine.reply = list({
      hooks: [],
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
    const { el, button } = await setup(engine);
    expect(el().querySelector('sc-data-grid')!.textContent).toContain(
      'No hook runs now. The ones you turned off are below.',
    );
    expect(button('Put back')).toBeTruthy();
  });

  it('should switch to the review board, open a card in the side panel, and turn one off with the same confirm', async () => {
    const { el, settle, button, detail, engine } = await setup();
    button('Review')!.click();
    await settle();
    expect(el().querySelector('sc-hook-board')).toBeTruthy();
    expect(el().querySelector('sc-data-grid')).toBeNull();
    expect(el().querySelector('input.search')).toBeNull();

    const guard = [...el().querySelectorAll('.hook-card')].find((c) =>
      c.textContent!.includes('node guard.js'),
    )!;
    [...guard.querySelectorAll('button')].find((b) => b.textContent!.trim() === 'Open')!.click();
    await settle();
    expect(detail()).toContain('node guard.js');

    const ask = vi.spyOn(window, 'confirm').mockReturnValue(true);
    [...guard.querySelectorAll('button')]
      .find((b) => b.textContent!.trim() === 'Turn off')!
      .click();
    await settle();
    expect(ask).toHaveBeenCalled();
    expect(engine.calls.find((c) => c.method === 'hooks.turn_off')?.params).toMatchObject({
      event: 'PreToolUse',
    });
    expect(button('Undo')).toBeTruthy();

    button('List')!.click();
    await settle();
    expect(el().querySelector('sc-data-grid')).toBeTruthy();
  });
  it('should open a hook from its board card at the Fix section', async () => {
    const engine = new FakeEngine();
    engine.fixable = true;
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    try {
      const { el, settle, button, detail } = await setup(engine);
      button('Review')!.click();
      await settle();
      const guard = [...el().querySelectorAll('.hook-card')].find((c) =>
        c.textContent!.includes('node guard.js'),
      )!;
      [...guard.querySelectorAll('button')].find((b) => b.textContent!.trim() === 'Fix')!.click();
      await settle();
      expect(detail()).toContain('node guard.js');
      expect(detail()).toContain('Set its timeout to 60 seconds.');
      expect(scrolled).toHaveBeenCalled();
    } finally {
      delete (Element.prototype as Partial<Element>).scrollIntoView;
    }
  });

  it('should put back the script, then the settings, when undoing Claude’s fix', async () => {
    const engine = new FakeEngine();
    engine.claude = claudeOf({ proposal: proposalOf() });
    const { el, settle, button } = await setup(engine);
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    button('Apply Claude’s fix')!.click();
    await settle();
    expect(el().querySelector('.undo-bar')!.textContent).toContain('Fixed a Stop hook');
    expect(engine.calls.filter((c) => c.method === 'hooks.list')).toHaveLength(2);
    button('Undo')!.click();
    await settle();
    const undos = engine.calls.filter((c) => c.method.endsWith('undo'));
    expect(undos).toEqual([
      { method: 'hooks.script_undo', params: { change_id: 'fc_1' } },
      { method: 'hooks.undo', params: { change_id: 'sw_2' } },
    ]);
  });
});
