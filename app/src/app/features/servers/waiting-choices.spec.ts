import { TestBed } from '@angular/core/testing';
import { By } from '@angular/platform-browser';
import { describe, expect, it, vi } from 'vitest';
import { Server, ServerState, ServersList } from '../../core/server-models';
import { groupServers, needsYou } from './server-groups';
import { projectEntries, projectRows } from './project-view';
import { A, Rig, SERVER, setup } from './servers-page.rig';
import { SwitchDialog } from './switch-dialog';
import { waitingCopies } from './waiting';

const B = 'C:\\code\\beta';
const NAMES = new Map([
  [A, 'alpha'],
  [B, 'beta'],
]);
const PROJECTS = [
  { path: A, name: 'alpha' },
  { path: B, name: 'beta' },
];

const yours = (states: Record<string, ServerState>): Server => ({ ...SERVER, states });
const theirs = (path: string, over: Partial<Server> = {}): Server => ({
  ...SERVER,
  key: `project:${path}`,
  scope: 'project',
  project: path,
  transport: 'http',
  url: 'https://files.test/mcp',
  states: { [path]: 'pending' },
  ...over,
});
const both = (...copies: Server[]): ServersList => ({
  servers: [yours({ [A]: 'on', [B]: 'on' }), ...copies],
  projects: PROJECTS,
  everywhere: 'everywhere',
  summaries: false,
});

function choices(rig: Rig): HTMLElement | null {
  rig.fixture.detectChanges();
  return (rig.fixture.nativeElement as HTMLElement).querySelector('sc-waiting-choices section');
}

function button(root: ParentNode | null, group: string, text: string): HTMLButtonElement {
  const box = root!.querySelector(`[aria-label="Choose for ${group}"]`)!;
  return [...box.querySelectorAll('button')].find((b) => b.textContent?.trim() === text)!;
}

describe('leaving a project copy as it is', () => {
  it('should stop asking about that project only', () => {
    const [group] = groupServers(both(theirs(A, { left: true }), theirs(B)).servers);
    expect(needsYou(group, NAMES).map((a) => a.text)).toEqual([
      'Optional: beta has its own version. Yours runs there until you choose.',
    ]);
    const rows = projectRows([group], group.copies, PROJECTS, NAMES);
    expect(rows.map((r) => [r.name, r.asks.length])).toEqual([
      ['alpha', 0],
      ['beta', 1],
    ]);
  });

  it('should ask again, urgently, once nothing of the server runs there', () => {
    const list = [yours({ [A]: 'off', [B]: 'on' }), theirs(A, { left: true })];
    const [group] = groupServers(list);
    expect(waitingCopies(list)[0].left).toBe(false);
    expect(needsYou(group, NAMES)).toEqual([{ text: 'Approve or reject in alpha', urgent: true }]);
  });

  it('should keep the choice reachable in the project view', () => {
    const groups = groupServers(both(theirs(A, { left: true })).servers);
    expect(projectEntries(groups, A)[0].waiting?.left).toBe(true);
  });
});

describe('the choices on the servers page', () => {
  it('should show a choice for each waiting project while your own copy is the one shown', async () => {
    const rig = await setup(both(theirs(A), theirs(B)));
    const text = choices(rig)!.textContent!;
    expect(text).toContain('alpha');
    expect(text).toContain('beta');
    expect(text).toContain('https://files.test/mcp');
  });

  it('should say so when the project’s version runs the same thing as yours', async () => {
    const terms = (rig: Rig) => [...choices(rig)!.querySelectorAll('dt')].map((d) => d.textContent);
    const same = await setup(both(theirs(A, { transport: 'stdio', url: '' })));
    expect(terms(same)).toEqual(['Both run']);
    TestBed.resetTestingModule();
    expect(terms(await setup(both(theirs(A))))).toEqual(['Its version', 'Yours']);
  });

  it.each([
    ['header', { header_names: ['Authorization'] }],
    ['environment', { env_names: ['Authorization'] }],
  ])(
    'should not call two versions the same when only their %s settings differ',
    async (_, over) => {
      const same = { transport: 'stdio' as const, url: '' };
      const text = choices(await setup(both(theirs(A, { ...same, ...over }))))!.textContent!;
      expect(text).not.toContain('Both run');
      expect(text).toContain('with Authorization set');
    },
  );

  it('should not speak of your version where you have none', async () => {
    const rig = await setup({ ...both(), servers: [theirs(A)] });
    expect(choices(rig)!.textContent).not.toMatch(/version|yours/i);
  });

  it('should show nothing when no project copy waits', async () => {
    expect(choices(await setup())).toBeNull();
  });

  it.each([
    ['Approve…', 'approve'],
    ['Reject…', 'reject'],
  ])(
    'should open the %s preview for the project whose button was pressed',
    async (text, action) => {
      const rig = await setup(both(theirs(A), theirs(B)));
      const dialog = rig.fixture.debugElement.query(By.directive(SwitchDialog)).componentInstance;
      const open = vi.spyOn(dialog as SwitchDialog, 'open').mockImplementation(() => undefined);
      button(choices(rig), 'beta', text).click();
      expect(open).toHaveBeenCalledWith(
        expect.objectContaining({
          action,
          scope: B,
          server: expect.objectContaining({ key: theirs(B).key }),
        }),
      );
    },
  );

  it('should save Leave it for that project’s copy, then offer to ask again', async () => {
    const rig = await setup(both(theirs(A), theirs(B)));
    rig.engine.list = both(theirs(A), theirs(B, { left: true }));
    button(choices(rig), 'beta', 'Leave it').click();
    await new Promise((r) => setTimeout(r));
    expect(rig.engine.leaves).toEqual([{ key: theirs(B).key, left: true }]);
    button(choices(rig), 'beta', 'Ask me again').click();
    expect(rig.engine.leaves.at(-1)).toEqual({ key: theirs(B).key, left: false });
  });

  it('should not offer Leave it where nothing runs until you decide', async () => {
    const rig = await setup({ ...both(), servers: [theirs(A)] });
    expect(button(choices(rig), 'alpha', 'Approve…')).toBeTruthy();
    expect(button(choices(rig), 'alpha', 'Leave it')).toBeUndefined();
  });

  it('should take the column’s Choose button to that server’s choices', async () => {
    const other = { ...theirs(B), key: 'project:b:zeta', name: 'zeta' };
    const rig = await setup(both(theirs(A), other));
    rig.fixture.detectChanges();
    const page = rig.fixture.nativeElement as HTMLElement;
    document.body.append(page);
    page.querySelector<HTMLButtonElement>('sc-data-grid [aria-label="Choose for files"]')!.click();
    await rig.fixture.whenStable();
    expect(document.activeElement?.id).toBe('choices-title');
    expect(page.querySelector('sc-server-detail h2')?.textContent).toContain('files');
  });
});
