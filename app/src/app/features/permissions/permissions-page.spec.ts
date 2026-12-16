import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { EngineEvent } from '../../core/models';
import { PermissionFile, PermissionList } from '../../core/permission-models';
import { fileOf, permissionList, rule, summary } from './permission-words.spec';
import { PermissionsPage } from './permissions-page';

const USER = summary({ counts: { allow: 2, ask: 0, deny: 1 } });
const MANAGED = summary({
  scope: 'managed',
  file: 'C:/Program Files/ClaudeCode/managed-settings.json',
  editable: false,
  counts: { allow: 0, ask: 0, deny: 1 },
});
const BIG = summary({
  scope: 'local',
  project_name: 'big-project',
  file: 'C:/repos/big/.claude/settings.local.json',
  counts: { allow: 0, ask: 0, deny: 150 },
});

const FILES: Readonly<Record<string, PermissionFile>> = {
  [USER.file]: fileOf(USER, {
    allow: [
      rule({ rule: 'Bash(npm test)', index: 0, version: 'a0' }),
      rule({
        rule: 'Bash',
        index: 1,
        version: 'a1',
        notes: [{ level: 'review', code: 'every_command', text: 'Claude may run any command.' }],
      }),
    ],
    ask: [],
    deny: [rule({ rule: 'Read(.env)', index: 0, version: 'd0' })],
  }),
  [MANAGED.file]: fileOf(MANAGED, { allow: [], ask: [], deny: [rule({ rule: 'WebFetch' })] }),
  [BIG.file]: fileOf(BIG, {
    allow: [],
    ask: [],
    deny: Array.from({ length: 150 }, (_, i) =>
      rule({ rule: `Bash(tool-${i})`, index: i, version: `d${i}` }),
    ),
  }),
};

class FakeEngine {
  readonly calls: { method: string; params: Record<string, unknown> }[] = [];
  fail = '';
  reply: PermissionList = permissionList({ files: [USER, MANAGED, BIG] });
  on(_handler: (e: EngineEvent) => void): () => void {
    return () => undefined;
  }
  call<T>(method: string, params: Record<string, unknown> = {}): Promise<T> {
    this.calls.push({ method, params });
    if (method === 'permissions.list') return Promise.resolve(this.reply as T);
    if (method === 'permissions.get') return Promise.resolve(FILES[params['file'] as string] as T);
    if (method === this.fail)
      return Promise.reject(new Error('The allow list already has that rule.'));
    return Promise.resolve({ change_id: 'sw_1', text: 'Added Bash(ls) to allow' } as T);
  }
}

async function setup(engine = new FakeEngine()) {
  TestBed.configureTestingModule({
    providers: [provideRouter([]), { provide: Engine, useValue: engine }],
  });
  const fixture = TestBed.createComponent(PermissionsPage);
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
  const rowButton = (file: string) =>
    el().querySelector<HTMLButtonElement>(`[data-ref="${file}"]`)!;
  const detail = () => el().querySelector('.detail')!.textContent!.replace(/\s+/g, ' ');
  const type = (selector: string, value: string) => {
    const input = el().querySelector<HTMLInputElement>(selector)!;
    input.value = value;
    input.dispatchEvent(new Event('input'));
  };
  await settle();
  return { el, settle, button, rowButton, detail, type, engine };
}

describe('PermissionsPage', () => {
  afterEach(() => vi.restoreAllMocks());

  it('should group files, organization first, and open the first one’s rules', async () => {
    const { el, detail, engine } = await setup();
    const bands = [...el().querySelectorAll('.group-head .title')].map((t) =>
      t.textContent!.trim(),
    );
    expect(bands).toEqual(['From your organization', 'Yours', 'Projects, this computer']);
    expect(engine.calls[1]).toEqual({ method: 'permissions.get', params: { file: MANAGED.file } });
    expect(detail()).toContain('Set by your organization, so it’s only shown here.');
    expect(el().querySelector('#new-rule')).toBeNull();
    expect([...el().querySelectorAll('.rules li')].map((l) => l.textContent!.trim())).toEqual([
      'WebFetch',
    ]);
  });

  it('should show a file’s rules with their notes and remove one after asking', async () => {
    const { rowButton, settle, detail, el, engine } = await setup();
    rowButton(USER.file).click();
    await settle();
    expect(detail()).toContain('Claude may run any command.');
    vi.spyOn(window, 'confirm').mockReturnValue(true);
    el().querySelector<HTMLButtonElement>('[aria-label="Remove Bash"]')!.click();
    await settle();
    const removed = engine.calls.find((c) => c.method === 'permissions.remove')!;
    expect(removed.params).toEqual({ file: USER.file, list: 'allow', index: 1, version: 'a1' });
    expect(el().querySelector('.undo-bar')!.textContent).toContain('Added Bash(ls) to allow');
  });

  it('should add a rule to the chosen list, and catch a typo without the engine', async () => {
    const { rowButton, settle, el, button, type, engine } = await setup();
    rowButton(USER.file).click();
    await settle();
    type('#new-rule', 'two words');
    await settle();
    button('Add')!.click();
    await settle();
    expect(el().querySelector('[role="alert"]')!.textContent).toContain('Tool or Tool(…)');
    expect(engine.calls.some((c) => c.method === 'permissions.add')).toBe(false);
    const select = el().querySelector<HTMLSelectElement>('select')!;
    select.value = 'deny';
    select.dispatchEvent(new Event('change'));
    type('#new-rule', ' Bash(rm -rf /) ');
    await settle();
    button('Add')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'permissions.add')!.params).toEqual({
      file: USER.file,
      list: 'deny',
      rule: 'Bash(rm -rf /)',
    });
    expect(el().querySelector<HTMLInputElement>('#new-rule')!.value).toBe('');
  });

  it('should show the engine’s refusal next to the form', async () => {
    const engine = new FakeEngine();
    engine.fail = 'permissions.add';
    const { rowButton, settle, el, button, type } = await setup(engine);
    rowButton(USER.file).click();
    await settle();
    type('#new-rule', 'Bash');
    await settle();
    button('Add')!.click();
    await settle();
    expect(el().querySelector('[role="alert"]')!.textContent).toContain('already has that rule');
  });

  it('should show the first 100 rules of a long list until asked for all', async () => {
    const { rowButton, settle, el, button, type } = await setup();
    rowButton(BIG.file).click();
    await settle();
    const shown = () => el().querySelectorAll('.rules[data-list="deny"] li').length;
    expect(shown()).toBe(100);
    button('Show all 150 rules')!.click();
    await settle();
    expect(shown()).toBe(150);
    type('.filter', 'tool-14');
    await settle();
    expect(shown(), 'tool-14 and tool-140 … tool-149').toBe(11);
  });

  it('should undo a change listed as made here', async () => {
    const engine = new FakeEngine();
    engine.reply = permissionList({
      files: [USER],
      recent: [
        {
          change_id: 'sw_9',
          text: 'Removed Bash from allow',
          file: USER.file,
          at: '2026-12-16T10:00:00+00:00',
        },
      ],
    });
    const { settle, button } = await setup(engine);
    button('Undo')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'permissions.undo')!.params).toEqual({
      change_id: 'sw_9',
    });
  });
});
