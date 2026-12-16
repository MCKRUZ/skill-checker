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
    // A fresh copy each time, as the real engine's JSON is: a read after a change brings new rows.
    if (method === 'permissions.list') return Promise.resolve(structuredClone(this.reply) as T);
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
  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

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
    const select = el().querySelector<HTMLSelectElement>('select[aria-label="Which list"]')!;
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
    const reads = engine.calls.filter((c) => c.method === 'permissions.get');
    expect(reads.at(-1)!.params, 'the file is read again after the change').toEqual({
      file: USER.file,
    });
    expect(reads.length).toBe(3);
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
    type('.detail .filter', 'tool-14');
    await settle();
    expect(shown(), 'tool-14 and tool-140 … tool-149').toBe(11);
  });

  it('should sort by every column, either way', async () => {
    const { el, settle } = await setup();
    const heads = [...el().querySelectorAll<HTMLButtonElement>('thead button.sort')];
    expect(heads.map((b) => b.textContent!.trim())).toEqual([
      'Settings file',
      'Whose',
      'Allowed',
      'Asks',
      'Never',
    ]);
    expect(el().querySelectorAll('thead th[aria-sort]').length).toBe(5);
    const groupBy = el().querySelector<HTMLSelectElement>('.bar select')!;
    groupBy.value = 'none';
    groupBy.dispatchEvent(new Event('change'));
    heads[4].click();
    await settle();
    const names = () => [...el().querySelectorAll('button.row')].map((b) => b.textContent!.trim());
    expect(names(), 'most "never" rules first').toEqual([
      'big-project',
      'Your organization’s settings',
      'Your settings',
    ]);
    heads[4].click();
    await settle();
    expect(names()[0]).not.toBe('big-project');
  });

  it('should move the selection with the arrow keys', async () => {
    const { el, settle, detail } = await setup();
    el()
      .querySelector('button.row[aria-current="true"]')!
      .dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    await settle();
    expect(el().querySelector('.detail h2')!.textContent!.trim()).toBe('Your settings');
    expect(document.activeElement?.textContent?.trim()).toBe('Your settings');
    expect(detail()).toContain('Bash(npm test)');
  });

  it('should say when no settings file matches the search, and clear it', async () => {
    const { el, settle, button, type } = await setup();
    type('input.search', 'nothing like it');
    await settle();
    expect(el().textContent).toContain('No settings file matches “nothing like it”.');
    expect(el().querySelector('.detail')).toBeNull();
    button('Clear search')!.click();
    await settle();
    expect(el().querySelectorAll('button.row').length).toBe(3);
  });

  it('should open the first file the search keeps', async () => {
    const { el, settle, type, detail } = await setup();
    type('input.search', 'big');
    await settle();
    expect(el().querySelector('.detail h2')!.textContent!.trim()).toBe('big-project');
    expect(detail()).toContain('Bash(tool-0)');
  });

  it('should keep a half-typed rule on its file when the table shows another file first', async () => {
    const { el, settle, type, button, engine } = await setup();
    type('input.search', 'big');
    await settle();
    type('#new-rule', 'Bash(make)');
    await settle();
    type('input.search', '');
    await settle();
    expect(el().querySelector('button.row')!.getAttribute('data-ref')).toBe(MANAGED.file);
    expect(el().querySelector('.detail h2')!.textContent!.trim()).toBe('big-project');
    expect(el().querySelector<HTMLInputElement>('#new-rule')!.value).toBe('Bash(make)');
    button('Add')!.click();
    await settle();
    expect(engine.calls.find((c) => c.method === 'permissions.add')!.params).toMatchObject({
      file: BIG.file,
    });
  });

  // Measured in jsdom: about 0.5 s to first show 1,250 files (the old hand-built table took about 0.13 s).
  it('should list every one of 1,250 settings files, with no cap', async () => {
    const many = Array.from({ length: 1249 }, (_, i) =>
      summary({
        scope: i % 2 ? 'local' : 'project',
        project_name: `project-${String(Math.floor(i / 2)).padStart(4, '0')}`,
        file: `C:/repos/p${i}/.claude/settings${i % 2 ? '.local' : ''}.json`,
        counts: { allow: i % 40, ask: i % 3, deny: i % 7 },
      }),
    );
    const engine = new FakeEngine();
    engine.reply = permissionList({ files: [USER, ...many] });
    const start = performance.now();
    const { el, detail } = await setup(engine);
    expect(performance.now() - start, 'a hang, not a slow machine').toBeLessThan(5000);
    expect(el().querySelectorAll('button.row[data-ref]').length).toBe(1250);
    expect(el().querySelector('button.row[aria-current="true"]')!.textContent!.trim()).toBe(
      'Your settings',
    );
    expect(detail()).toContain('Bash(npm test)');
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
