import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { Server, ServersList } from '../../core/server-models';
import { ServersPage } from './servers-page';
import { A, SERVER, LIST, CHANGE, HAIKU, OPUS, job, Rig, setup } from './servers-page.rig';

describe('ServersPage', () => {
  beforeAll(() => {
    // jsdom has no modal dialogs; these behave like the browser's for what the dialogs rely on.
    HTMLDialogElement.prototype.showModal = function (this: HTMLDialogElement) {
      this.open = true;
    };
    HTMLDialogElement.prototype.close = function (this: HTMLDialogElement) {
      if (!this.open) return;
      this.open = false;
      this.dispatchEvent(new Event('close'));
    };
  });

  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it('should settle a switch whose job finished before its start call replied', async () => {
    const { engine, notify, started, busy } = await setup();
    const good = vi.spyOn(notify, 'good');

    engine.emit('job.finished', { ...job('done'), job: 'j1', result: { changes: [CHANGE] } });
    started(job('running'));

    expect(busy()).toBe(false);
    expect(good).toHaveBeenCalledOnce();
  });

  it('should hold switching while a job runs and offer Undo when it is done', async () => {
    const { fixture, engine, notify, started, busy } = await setup();
    const good = vi.spyOn(notify, 'good');

    started(job('running'));
    expect(busy()).toBe(true);

    engine.emit('job.finished', { ...job('done'), job: 'j1', result: { changes: [CHANGE] } });
    expect(busy()).toBe(false);
    expect(good).toHaveBeenCalledWith('Turn off files', 'Turned off in alpha');
    expect(fixture.nativeElement.querySelector('.undo-bar').textContent).toContain(
      'files: Turned off in alpha',
    );
  });

  it('should report a failed job as an error', async () => {
    const { engine, notify, started, busy } = await setup();
    const good = vi.spyOn(notify, 'good');
    const error = vi.spyOn(notify, 'error');

    started(job('running'));
    engine.emit('job.finished', { ...job('error'), job: 'j1' });

    expect(busy()).toBe(false);
    expect(error).toHaveBeenCalledWith('Turn off files did not finish', 'disk full');
    expect(good).not.toHaveBeenCalled();
  });

  it('should read the servers again when they change', async () => {
    const { engine } = await setup();
    const before = engine.lists;

    engine.emit('servers.changed', { key: SERVER.key });

    expect(engine.lists).toBe(before + 1);
  });

  it('should stop listening to the engine when the page goes away', async () => {
    const { fixture, engine } = await setup();
    expect(engine.handlers.length).toBe(1);

    fixture.destroy();

    expect(engine.handlers.length).toBe(0);
  });

  it('should show a running connection test on its server and report how it went', async () => {
    const { engine, notify, clickTest, text, busy } = await setup();
    const good = vi.spyOn(notify, 'good');
    engine.testReply = { ...job('running'), id: 'p1', kind: 'probe' };

    await clickTest();
    expect(text()).toContain('Testing…');
    expect(busy()).toBe(false);

    const result = { status: 'ok', tools: [{ name: 'read', description: '' }], loaded: 1234 };
    engine.emit('job.finished', { ...job('done'), id: 'p1', job: 'p1', result });

    expect(text()).not.toContain('Testing…');
    expect(good).toHaveBeenCalledWith('files works', '1 tool, ~1.2k tokens at start');
  });

  it('should ask before testing an unapproved server, then test with the confirmation', async () => {
    const { fixture, engine, clickTest } = await setup();
    engine.testReply = { needs_confirm: true, runs: 'npx files-mcp', reason: 'Not approved.' };

    await clickTest();
    const dialog = (fixture.nativeElement as HTMLElement).querySelector('sc-run-confirm-dialog')!;
    expect(dialog.textContent).toContain('npx files-mcp');

    engine.testReply = { ...job('running'), id: 'p2' };
    const run = [...dialog.querySelectorAll('button')].find(
      (b) => b.textContent?.trim() === 'Run it',
    )!;
    run.click();
    await fixture.whenStable();

    expect(engine.tests).toEqual([
      { key: SERVER.key, model: HAIKU },
      { key: SERVER.key, model: HAIKU, confirmed: true },
    ]);
  });

  it('should send the model picked next to Test connection, also once an unapproved server is confirmed', async () => {
    const { fixture, engine, clickTest } = await setup();
    const menu = (fixture.nativeElement as HTMLElement).querySelector(
      'sc-server-detail select[aria-label="Model for Test connection"]',
    ) as HTMLSelectElement;
    menu.value = OPUS;
    menu.dispatchEvent(new Event('change'));
    engine.testReply = { needs_confirm: true, runs: 'npx files-mcp', reason: 'Not approved.' };

    await clickTest();
    engine.testReply = { ...job('running'), id: 'p4' };
    const dialog = (fixture.nativeElement as HTMLElement).querySelector('sc-run-confirm-dialog')!;
    [...dialog.querySelectorAll('button')].find((b) => b.textContent?.trim() === 'Run it')!.click();
    await fixture.whenStable();

    // The pick is for the summary Claude writes after the test; the setting (Haiku) is left as it was.
    expect(engine.tests).toEqual([
      { key: SERVER.key, model: OPUS },
      { key: SERVER.key, model: OPUS, confirmed: true },
    ]);
  });

  it('should start one test when Test connection is clicked twice before the engine replies', async () => {
    const { fixture, engine, text } = await setup();
    engine.testReply = { ...job('running'), id: 'p3', kind: 'probe' };
    const test = [
      ...(fixture.nativeElement as HTMLElement).querySelectorAll('sc-server-detail button'),
    ].find((b) => b.textContent?.trim() === 'Test connection') as HTMLButtonElement;

    test.click();
    test.click();
    expect(text()).toContain('Testing…');
    await new Promise((r) => setTimeout(r));
    await fixture.whenStable();

    expect(engine.tests).toEqual([{ key: SERVER.key, model: HAIKU }]);
    expect(text()).toContain('Testing…');
  });

  describe('what a server does', () => {
    const DESCRIBED: Server = {
      ...SERVER,
      about: [
        { source: 'npm', text: 'Docs for any library', name: 'docs-mcp' },
        { source: 'plugin', text: 'Library tools', name: 'libs', shared: 3 },
      ],
      test: {
        status: 'ok',
        latency_ms: 50,
        error: '',
        server_name: 'files',
        server_version: '1',
        protocol_version: '2025-06-18',
        tools: [],
        at_start: 100,
        all_tools: 900,
        loaded: 100,
        at: '2026-12-15T10:00:00Z',
      },
    };

    function page(rig: Rig): HTMLElement {
      rig.fixture.detectChanges();
      return rig.fixture.nativeElement as HTMLElement;
    }

    it('should describe each server under its name, best description first', async () => {
      const rig = await setup({ ...LIST, servers: [DESCRIBED] });
      expect(page(rig).querySelector('tbody .about')?.textContent?.trim()).toBe(
        'Docs for any library',
      );
    });

    it('should list every description in the detail pane with where it came from', async () => {
      const rig = await setup({ ...LIST, servers: [DESCRIBED] });
      const about = page(rig)
        .querySelector('sc-server-detail .about')!
        .textContent!.replace(/\s+/g, ' ');
      expect(about).toContain('Docs for any library From its npm page, docs-mcp');
      expect(about).toContain(
        'Library tools The libs plugin’s description, shared by its 3 servers',
      );
    });

    it('should say how to get Claude’s summary while Use LLM analysis is off', async () => {
      const rig = await setup({ ...LIST, servers: [DESCRIBED] });
      expect(page(rig).querySelector('sc-server-detail .about')?.textContent).toContain(
        'turn on Use LLM analysis in Settings',
      );
    });

    it('should say so when nothing describes a server yet', async () => {
      const rig = await setup();
      expect(page(rig).querySelector('tbody .about')).toBeNull();
      expect(page(rig).querySelector('sc-server-detail .about')?.textContent).toContain(
        'Nothing describes it yet',
      );
    });
  });

  describe('a server set up in more than one place', () => {
    const LOCAL: Server = {
      ...SERVER,
      key: `local:${A}:files`,
      scope: 'local',
      project: A,
      states: { [A]: 'on' },
    };
    const TWO: ServersList = {
      ...LIST,
      servers: [{ ...SERVER, states: { [A]: 'shadowed' } }, LOCAL],
    };

    function detailTag(rig: Rig): string {
      rig.fixture.detectChanges();
      const el = rig.fixture.nativeElement as HTMLElement;
      return el.querySelector('sc-server-detail .tags .tag')?.textContent?.trim() ?? '';
    }

    function radios(rig: Rig): HTMLInputElement[] {
      rig.fixture.detectChanges();
      return [
        ...(rig.fixture.nativeElement as HTMLElement).querySelectorAll<HTMLInputElement>(
          'sc-server-detail input[type="radio"]',
        ),
      ];
    }

    it('should show it on one row and count it once in the heading', async () => {
      const rig = await setup(TWO);
      rig.fixture.detectChanges();
      const rows = (rig.fixture.nativeElement as HTMLElement).querySelectorAll('tbody tr');
      expect(rows.length).toBe(1);
      expect(rig.text()).toContain('Set up in 2 places');
      expect(rig.text()).toMatch(/1\s+server\s+across 1\s+project;/);
    });

    it('should switch the detail pane between its copies', async () => {
      const rig = await setup(TWO);
      expect(detailTag(rig)).toBe('Just for alpha, on this PC');
      expect(radios(rig).map((r) => r.checked)).toEqual([true, false]);
      radios(rig)[1].click();
      expect(detailTag(rig)).toBe('Yours, for every project');
    });

    it('should keep the chosen copy when the servers are read again', async () => {
      const rig = await setup(TWO);
      radios(rig)[1].click();
      rig.engine.emit('servers.changed', { key: SERVER.key });
      await rig.fixture.whenStable();
      expect(detailTag(rig)).toBe('Yours, for every project');
    });
  });
});
