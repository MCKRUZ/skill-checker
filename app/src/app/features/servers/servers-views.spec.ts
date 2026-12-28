import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { filterText } from '../../shared/filters/filters.testing';
import { By } from '@angular/platform-browser';
import { Server, ServersList } from '../../core/server-models';
import { ServersPage } from './servers-page';
import { SwitchDialog } from './switch-dialog';
import { A, SERVER, LIST, job, Rig, setup } from './servers-page.rig';

describe('ServersPage views and table', () => {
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

  describe('by project', () => {
    const B = 'C:\\code\\beta';
    const LOCAL: Server = {
      ...SERVER,
      key: `local:${A}:files`,
      scope: 'local',
      project: A,
      states: { [A]: 'on' },
    };
    const TWO: ServersList = {
      servers: [{ ...SERVER, states: { [A]: 'shadowed', [B]: 'on' } }, LOCAL],
      projects: [
        { path: A, name: 'alpha' },
        { path: B, name: 'beta' },
      ],
      everywhere: 'everywhere',
      summaries: false,
    };

    function el(rig: Rig): HTMLElement {
      rig.fixture.detectChanges();
      return rig.fixture.nativeElement as HTMLElement;
    }

    function button(rig: Rig, scope: string, text: string): HTMLButtonElement {
      return [...el(rig).querySelectorAll<HTMLButtonElement>(`${scope} button`)].find(
        (b) => b.textContent?.trim() === text,
      )!;
    }

    async function byProject(): Promise<Rig> {
      const rig = await setup(TWO);
      button(rig, '.views', 'By project').click();
      return rig;
    }

    it('should describe each server by the copy that runs in the chosen project', async () => {
      const rig = await setup({
        ...TWO,
        servers: [
          { ...TWO.servers[0], about: [{ source: 'server', text: 'Your copy' }] },
          { ...LOCAL, about: [{ source: 'server', text: 'This project’s copy' }] },
        ],
      });
      button(rig, '.views', 'By project').click();
      expect(el(rig).querySelector('sc-project-detail .about')?.textContent?.trim()).toBe(
        'This project’s copy',
      );
    });

    it('should list one row per project', async () => {
      const rig = await byProject();
      const rows = [...el(rig).querySelectorAll('tbody tr')].map((r) =>
        r.querySelector('.row')?.textContent?.trim(),
      );
      expect(rows).toEqual(['alpha', 'beta']);
    });

    it('should sort the project table by every column, either way', async () => {
      const rig = await byProject();
      const heads = [...el(rig).querySelectorAll<HTMLButtonElement>('thead button.sort')];
      expect(heads.map((b) => b.textContent!.trim())).toEqual([
        'Project',
        'Servers that start',
        'Needs you',
        'Context at start',
      ]);
      for (const head of heads) {
        head.click();
        const sorted = () => {
          rig.fixture.detectChanges();
          return head.closest('th')!.getAttribute('aria-sort');
        };
        const first = sorted();
        head.click();
        expect([first, sorted()].sort()).toEqual(['ascending', 'descending']);
      }
      button(rig, 'thead', 'Project').click();
      button(rig, 'thead', 'Project').click();
      expect([...el(rig).querySelectorAll('button.row')].map((b) => b.textContent!.trim())).toEqual(
        ['beta', 'alpha'],
      );
    });

    it('should switch a server in the chosen project only, never everywhere', async () => {
      const rig = await byProject();
      const dialog = rig.fixture.debugElement.query(By.directive(SwitchDialog))
        .componentInstance as SwitchDialog;
      const open = vi.spyOn(dialog, 'open').mockImplementation(() => undefined);
      button(rig, 'sc-project-detail', 'Turn off…').click();
      expect(open).toHaveBeenCalledTimes(1);
      expect(open.mock.calls[0][0].scope).toBe(A);
      expect(open.mock.calls[0][0].server.key).toBe(LOCAL.key);
    });

    it('should test the copy that runs in the chosen project', async () => {
      const rig = await byProject();
      rig.engine.testReply = job('running');
      button(rig, 'sc-project-detail', 'Test connection').click();
      await rig.fixture.whenStable();
      expect(rig.engine.tests).toEqual([{ key: LOCAL.key, model: 'claude-haiku-5-5' }]);
    });
  });

  describe('by status', () => {
    const RUNS: Server = { ...SERVER, key: 'user:aaa', name: 'aaa', states: { [A]: 'on' } };
    const OFF: Server = { ...SERVER, key: 'user:bbb', name: 'bbb', states: { [A]: 'off' } };
    const WAITS: Server = {
      ...SERVER,
      key: `project:${A}:zzz`,
      name: 'zzz',
      scope: 'project',
      project: A,
      states: { [A]: 'pending' },
    };
    const MIXED: ServersList = {
      servers: [RUNS, OFF, WAITS],
      projects: [{ path: A, name: 'alpha' }],
      everywhere: 'everywhere',
      summaries: false,
    };

    function el(rig: Rig): HTMLElement {
      rig.fixture.detectChanges();
      return rig.fixture.nativeElement as HTMLElement;
    }

    async function byStatus(list: ServersList = MIXED): Promise<Rig> {
      const rig = await setup(list);
      [...el(rig).querySelectorAll<HTMLButtonElement>('.views button')]
        .find((b) => b.textContent?.trim() === 'By status')!
        .click();
      return rig;
    }

    /** Headings and server names, top to bottom. */
    function lines(rig: Rig): string[] {
      return [...el(rig).querySelectorAll('.group-head .title, tbody .row')].map((e) =>
        e.textContent!.trim(),
      );
    }

    it('should put each server under Needs you, Running or Not running, in that order', async () => {
      const rig = await byStatus();
      expect(lines(rig)).toEqual(['Needs you', 'zzz', 'Running', 'aaa', 'Not running', 'bbb']);
    });

    it('should leave out a heading with no servers under it', async () => {
      const rig = await byStatus({ ...MIXED, servers: [RUNS] });
      expect(lines(rig)).toEqual(['Running', 'aaa']);
    });

    it('should show the headings on By status even after By server was grouped by a column', async () => {
      const rig = await setup(MIXED);
      const group = el(rig).querySelector<HTMLSelectElement>('.bar select')!;
      group.value = 'runs';
      group.dispatchEvent(new Event('change'));
      [...el(rig).querySelectorAll<HTMLButtonElement>('.views button')]
        .find((b) => b.textContent?.trim() === 'By status')!
        .click();
      expect(lines(rig)).toEqual(['Needs you', 'zzz', 'Running', 'aaa', 'Not running', 'bbb']);
    });

    it('should move the selection down through the headings in the order shown', async () => {
      const rig = await byStatus();
      const first = el(rig).querySelector<HTMLButtonElement>('tbody .row[aria-current="true"]')!;
      expect(first.textContent?.trim()).toBe('zzz');
      first.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
      expect(el(rig).querySelector('tbody .row[aria-current="true"]')?.textContent?.trim()).toBe(
        'aaa',
      );
    });
  });

  describe('the server table', () => {
    const RUNS: Server = { ...SERVER, key: 'user:aaa', name: 'aaa', states: { [A]: 'on' } };
    const BROKEN: Server = {
      ...SERVER,
      key: 'user:bbb',
      name: 'bbb',
      states: { [A]: 'on' },
      notes: [{ level: 'problem', code: 'secret_in_config', text: 'A secret sits in the file' }],
    };
    const IDLE: Server = { ...SERVER, key: 'user:ccc', name: 'ccc', states: { [A]: 'off' } };
    const THREE: ServersList = { ...LIST, servers: [RUNS, BROKEN, IDLE] };

    function el(rig: Rig): HTMLElement {
      rig.fixture.detectChanges();
      return rig.fixture.nativeElement as HTMLElement;
    }

    const names = (rig: Rig) =>
      [...el(rig).querySelectorAll('button.row')].map((b) => b.textContent!.trim());
    const current = (rig: Rig) =>
      el(rig).querySelector('button.row[aria-current="true"]')?.textContent?.trim();
    const head = (rig: Rig, text: string) =>
      [...el(rig).querySelectorAll<HTMLButtonElement>('thead button.sort')].find(
        (b) => b.textContent!.trim() === text,
      )!;

    it('should list the servers most urgent first until a column is sorted', async () => {
      const rig = await setup(THREE);
      expect(names(rig)).toEqual(['bbb', 'aaa', 'ccc']);
    });

    it('should sort by every column, either way', async () => {
      const rig = await setup(THREE);
      const heads = [...el(rig).querySelectorAll<HTMLButtonElement>('thead button.sort')];
      expect(heads.map((b) => b.textContent!.trim())).toEqual([
        'Server',
        'Runs in',
        'Needs you',
        'Context at start',
      ]);
      for (const h of heads) {
        h.click();
        const sorted = () => {
          rig.fixture.detectChanges();
          return h.closest('th')!.getAttribute('aria-sort');
        };
        const first = sorted();
        h.click();
        expect([first, sorted()].sort()).toEqual(['ascending', 'descending']);
      }
      head(rig, 'Server').click();
      expect(names(rig)).toEqual(['aaa', 'bbb', 'ccc']);
      head(rig, 'Server').click();
      expect(names(rig)).toEqual(['ccc', 'bbb', 'aaa']);
    });

    it('should keep the chosen server in the detail pane when a sort puts another row first', async () => {
      const rig = await setup(THREE);
      el(rig).querySelector<HTMLButtonElement>('button.row[data-ref="aaa"]')!.click();
      head(rig, 'Server').click();
      head(rig, 'Server').click();
      expect(names(rig)[0]).toBe('ccc');
      expect(current(rig)).toBe('aaa');
      expect(el(rig).querySelector('sc-server-detail h2')!.textContent!.trim()).toBe('aaa');
    });

    it('should move the selection and the focus with the arrow keys', async () => {
      const rig = await setup(THREE);
      el(rig)
        .querySelector('button.row[aria-current="true"]')!
        .dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
      rig.fixture.detectChanges();
      await rig.fixture.whenStable();
      expect(current(rig)).toBe('aaa');
      expect(document.activeElement?.textContent?.trim()).toBe('aaa');
    });

    it('should say when no server name matches, and clear the search', async () => {
      const rig = await setup(THREE);
      const search = el(rig).querySelector<HTMLInputElement>('input.search')!;
      search.value = 'nothing like it';
      search.dispatchEvent(new Event('input'));
      expect(el(rig).textContent).toContain('No server name matches.');
      expect(el(rig).querySelector('sc-server-detail')).toBeNull();
      [...el(rig).querySelectorAll<HTMLButtonElement>('sc-data-grid button')]
        .find((b) => b.textContent?.trim() === 'Clear search')!
        .click();
      expect(names(rig)).toEqual(['bbb', 'aaa', 'ccc']);
    });

    it('should close the details when a column filter leaves no server', async () => {
      const rig = await setup(THREE);
      const settle = async () => {
        await rig.fixture.whenStable();
        rig.fixture.detectChanges();
      };
      await settle();
      expect(el(rig).querySelector('sc-server-detail')).not.toBeNull();
      await filterText(el(rig), 'name', 'nothing like it', settle);
      expect(names(rig)).toEqual([]);
      expect(el(rig).querySelector('sc-server-detail')).toBeNull();
    });

    it('should choose and focus the row of a server that needs attention', async () => {
      const rig = await setup(THREE);
      head(rig, 'Server').click();
      expect(current(rig)).toBe('aaa');
      el(rig).querySelector<HTMLButtonElement>('.attention .item')!.click();
      rig.fixture.detectChanges();
      await rig.fixture.whenStable();
      expect(current(rig)).toBe('bbb');
      expect(document.activeElement?.getAttribute('data-ref')).toBe('bbb');
    });
  });
});
