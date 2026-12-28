import { Component, signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Engine } from '../../core/engine';
import { DataGrid, GRID_STORAGE } from './data-grid';
import { filterText, openFilter, pickFilter, typeIn } from '../filters/filters.testing';
import { GridColumn, GridGrouper } from './grid-model';
import { GridCell } from './grid-templates';

interface Tool {
  readonly name: string;
  readonly kind: string;
  readonly uses: number | null;
}

const TOOLS: readonly Tool[] = [
  { name: 'awl', kind: 'hand', uses: 4 },
  { name: 'drill', kind: 'power', uses: 9 },
  { name: 'file', kind: 'hand', uses: null },
  { name: 'saw', kind: 'power', uses: 1 },
];

const COLUMNS: readonly GridColumn<Tool>[] = [
  { id: 'name', header: 'Tool', value: (t) => t.name, filter: 'text', groupable: false },
  { id: 'kind', header: 'Kind', value: (t) => t.kind, filter: 'choice' },
  {
    id: 'uses',
    header: 'Uses',
    value: (t) => t.uses,
    filter: 'number',
    text: (t) => String(t.uses ?? '—'),
    firstDir: 'desc',
    align: 'end',
  },
];

const KINDS: readonly GridGrouper<Tool>[] = [
  {
    id: 'kind',
    label: 'Kind',
    key: (t) => t.kind,
    order: ['power', 'hand'],
    title: (k) => `${k} tools`,
  },
];

@Component({
  imports: [DataGrid, GridCell],
  template: `
    <sc-data-grid
      tableId="tools"
      label="Tools"
      lead="name"
      groupLabel="By kind"
      exportName="tools"
      [rows]="rows()"
      [columns]="columns"
      [rowKey]="key"
      [groupers]="groupers"
      [defaultSort]="{ id: 'name', desc: false }"
      [selected]="picked()"
      (pick)="refuse() || picked.set($event)"
      (order)="order.set($event)"
    >
      <ng-template scGridCell="uses" [scGridCellOf]="rows()" let-t>
        <b class="uses">{{ t.uses ?? 'none' }}</b>
      </ng-template>
    </sc-data-grid>
  `,
})
class Host {
  readonly rows = signal<readonly Tool[]>(TOOLS);
  readonly columns = COLUMNS;
  readonly groupers = KINDS;
  readonly key = (t: Tool) => t.name;
  readonly picked = signal<string | null>(null);
  /** Stands in for a page that says no, such as one keeping unsaved text. */
  readonly refuse = signal(false);
  readonly order = signal<readonly string[]>([]);
}

class MemoryStorage {
  readonly items = new Map<string, string>();
  getItem(k: string): string | null {
    return this.items.get(k) ?? null;
  }
  setItem(k: string, v: string): void {
    this.items.set(k, v);
  }
}

async function setup(storage = new MemoryStorage()) {
  TestBed.configureTestingModule({
    providers: [
      { provide: Engine, useValue: { call: vi.fn(), on: () => () => undefined } },
      { provide: GRID_STORAGE, useValue: storage },
    ],
  });
  const fixture: ComponentFixture<Host> = TestBed.createComponent(Host);
  await fixture.whenStable();
  fixture.detectChanges();
  const el = () => fixture.nativeElement as HTMLElement;
  const all = (sel: string) => [...el().querySelectorAll<HTMLElement>(sel)];
  const text = (n: Element) => n.textContent!.replace(/\s+/g, ' ').trim();
  const button = (label: string) => all('button').find((b) => text(b) === label)!;
  const update = async () => {
    fixture.detectChanges();
    await fixture.whenStable();
    fixture.detectChanges();
  };
  const choose = async (select: HTMLSelectElement, value: string) => {
    select.value = value;
    select.dispatchEvent(new Event('change'));
    await update();
  };
  return {
    fixture,
    storage,
    el,
    all,
    button,
    update,
    choose,
    rows: () => all('button.row').map(text),
    heads: () => all('thead tr:first-child th .sort').map(text),
    groups: () => all('.group-head .title').map(text),
  };
}

describe('the shared table', () => {
  afterEach(() => vi.restoreAllMocks());

  it('should show the page’s groups in their set order, each row under its group, with cell templates', async () => {
    const t = await setup();
    expect(t.groups()).toEqual(['power tools', 'hand tools']);
    expect(t.rows()).toEqual(['drill', 'saw', 'awl', 'file']);
    expect(t.all('.uses').map((b) => b.textContent)).toEqual(['9', '1', '4', 'none']);
  });

  it('should give each group its own row group, headed by the group', async () => {
    const t = await setup();
    const bodies = t.all('tbody');
    expect(bodies.length).toBe(2);
    expect(
      bodies.map((b) => b.querySelector('tr:first-child .title')?.textContent?.trim()),
    ).toEqual(['power tools', 'hand tools']);
    expect(bodies.map((b) => b.querySelectorAll('button.row').length)).toEqual([2, 2]);
  });

  it('should indent each row’s first cell one step per heading above it, and not at all ungrouped', async () => {
    const t = await setup();
    const firsts = () => t.all('tbody tr.click td:first-child');
    expect(firsts().map((td) => td.classList.contains('nest'))).toEqual([true, true, true, true]);
    expect(t.all('tbody tr.click').map((tr) => tr.style.getPropertyValue('--level'))).toEqual([
      '1',
      '1',
      '1',
      '1',
    ]);
    expect(t.all('tbody tr.click td.nest').length, 'only the first cell indents').toBe(4);
    expect(t.all('.group-head').map((tr) => tr.style.getPropertyValue('--level'))).toEqual([
      '0',
      '0',
    ]);
    await t.choose(t.el().querySelector<HTMLSelectElement>('.group select')!, 'none');
    expect(firsts().some((td) => td.classList.contains('nest'))).toBe(false);
  });

  it('should let the row’s own column take the room left, counting only its smallest width', async () => {
    const t = await setup();
    const cols = t.all('col');
    expect(cols.map((c) => c.style.width)).toEqual(['', '160px', '160px']);
    expect(t.el().querySelector('table')!.style.minWidth, 'Tool at 64 plus two at 160').toBe(
      '384px',
    );
  });

  it('should still count a folded group’s rows as kept, so its chosen row stays chosen', async () => {
    const t = await setup();
    t.all('.group-head .fold')[0].click();
    await t.update();
    expect(t.rows()).toEqual(['awl', 'file']);
    expect(t.fixture.componentInstance.order()).toEqual(['drill', 'saw', 'awl', 'file']);
  });

  it('should fold a group away and back', async () => {
    const t = await setup();
    const fold = t.all('.group-head .fold')[0];
    fold.click();
    await t.update();
    expect(fold.getAttribute('aria-expanded')).toBe('false');
    expect(t.rows()).toEqual(['awl', 'file']);
    fold.click();
    await t.update();
    expect(t.rows()).toEqual(['drill', 'saw', 'awl', 'file']);
  });

  it('should group by any column, or not at all', async () => {
    const t = await setup();
    const groupBy = t.el().querySelector<HTMLSelectElement>('.group select')!;
    await t.choose(groupBy, 'uses');
    expect(t.groups(), 'by value, missing last').toEqual(['1', '4', '9', '—']);
    await t.choose(groupBy, 'none');
    expect(t.groups()).toEqual([]);
    expect(t.rows()).toEqual(['awl', 'drill', 'file', 'saw']);
  });

  it('should filter from each column’s header, count what is left, and clear', async () => {
    const t = await setup();
    await filterText(t.el(), 'name', 'L', t.update);
    expect(t.rows()).toEqual(['drill', 'awl', 'file']);
    expect(t.el().querySelector('.tally')!.textContent).toContain('3 of 4 shown');
    await pickFilter(t.el(), 'kind', 'power', t.update);
    expect(t.rows()).toEqual(['drill']);
    await filterText(t.el(), 'name', 'zzz', t.update);
    expect(t.el().querySelector('td.none')!.textContent).toContain('No row matches.');
    t.button('Clear filters').click();
    await t.update();
    expect(t.rows()).toEqual(['drill', 'saw', 'awl', 'file']);
    expect(t.el().querySelector('.tally')).toBeNull();
  });

  it('should filter numbers by size, and show each filter with a way to take it off', async () => {
    const t = await setup();
    const editor = await openFilter(t.el(), 'uses', t.update);
    await typeIn(editor.querySelector('[aria-label="Uses from"]')!, '4', t.update);
    expect(t.rows(), '4 or more, never "contains a 4"').toEqual(['drill', 'awl']);
    expect(t.all('.on .edit').map((c) => c.textContent!.trim())).toEqual(['Uses: 4 or more']);
    t.el().querySelector<HTMLElement>('[aria-label="Remove the Uses filter"]')!.click();
    await t.update();
    expect(t.rows()).toHaveLength(4);
  });

  it('should still show and reach the filter of a column that is hidden', async () => {
    const t = await setup();
    await pickFilter(t.el(), 'kind', 'hand', t.update);
    expect(t.rows()).toEqual(['awl', 'file']);
    t.all('.menu li input')[1].click();
    await t.update();
    expect(t.heads()).toEqual(['Tool', 'Uses']);
    expect(t.rows(), 'hiding a column keeps its filter').toEqual(['awl', 'file']);
    t.el().querySelector<HTMLElement>('[aria-label="Remove the Kind filter"]')!.click();
    await t.update();
    t.all('.name')
      .find((b) => b.textContent!.includes('More filters'))!
      .click();
    await t.update();
    const list = t.all('sc-filter-editor .list button');
    expect(list.map((b) => b.textContent!.trim())).toEqual(['Kind']);
    list[0].click();
    await t.update();
    expect(t.all('sc-filter-editor .value').map((v) => v.textContent)).toEqual(['hand', 'power']);
  });

  it('should close a column’s filter when its button is pressed again', async () => {
    const t = await setup();
    const editor = await openFilter(t.el(), 'kind', t.update);
    expect(editor.querySelector('.title')!.textContent).toBe('Kind');
    await openFilter(t.el(), 'kind', t.update);
    expect(editor.querySelector('.title')).toBeNull();
  });

  it('should stay closed when the press that closed the list lands on its own button', async () => {
    const t = await setup();
    t.all('.menu li input')[1].click();
    await t.update();
    const more = t.all('.name').find((b) => b.textContent!.includes('More filters'))!;
    more.click();
    await t.update();
    expect(t.all('sc-filter-editor .list button').length).toBe(1);
    // What a browser does with a real press: the list closes on the way down, then the click arrives.
    more.dispatchEvent(new Event('pointerdown', { bubbles: true }));
    const closing = Object.assign(new Event('beforetoggle'), { newState: 'closed' });
    t.el().querySelector('sc-filter-editor .editor')!.dispatchEvent(closing);
    more.click();
    await t.update();
    expect(t.all('sc-filter-editor .list button').length).toBe(0);
  });

  it('should hide and move columns from the Columns menu, but never the row’s own column', async () => {
    const t = await setup();
    const boxes = t.all('.menu input[type="checkbox"]') as HTMLInputElement[];
    expect(boxes[0].disabled, 'the Tool column stays').toBe(true);
    boxes[1].click();
    await t.update();
    expect(t.heads()).toEqual(['Tool', 'Uses']);
    boxes[1].click();
    await t.update();
    (t.el().querySelector('[aria-label="Move Uses left"]') as HTMLButtonElement).click();
    await t.update();
    expect(t.heads()).toEqual(['Tool', 'Uses', 'Kind']);
  });

  it('should remember sort, widths, order, hidden columns and grouping for the next time', async () => {
    const storage = new MemoryStorage();
    const first = await setup(storage);
    first.button('Uses').click();
    (first.el().querySelector('[aria-label="Move Uses left"]') as HTMLButtonElement).click();
    (first.all('.menu input[type="checkbox"]')[1] as HTMLInputElement).click();
    await first.update();
    const edge = first
      .el()
      .querySelector<HTMLElement>('[role="separator"][aria-label^="Width of Uses"]')!;
    edge.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight' }));
    await first.choose(first.el().querySelector('.group select')!, 'none');
    first.fixture.destroy();
    TestBed.resetTestingModule();

    const again = await setup(storage);
    expect(again.heads()).toEqual(['Tool', 'Uses']);
    expect(again.groups()).toEqual([]);
    expect(again.rows(), 'most uses first, none last').toEqual(['drill', 'awl', 'saw', 'file']);
    expect(
      again
        .el()
        .querySelector('[role="separator"][aria-label^="Width of Uses"]')!
        .getAttribute('aria-valuenow'),
    ).toBe('176');
  });

  it('should move the selection with the arrow keys, Home and End, in the order shown', async () => {
    const t = await setup();
    const key = async (k: string) => {
      t.el()
        .querySelector('button.row[tabindex="0"]')!
        .dispatchEvent(new KeyboardEvent('keydown', { key: k, bubbles: true }));
      await t.update();
      return t.fixture.componentInstance.picked();
    };
    expect(await key('ArrowDown')).toBe('saw');
    expect(await key('End')).toBe('file');
    expect(await key('ArrowUp')).toBe('awl');
    expect(await key('Home')).toBe('drill');
    expect(document.activeElement?.textContent?.trim()).toBe('drill');
  });

  it('should keep the focus on the chosen row when the page refuses the move', async () => {
    const t = await setup();
    t.fixture.componentInstance.picked.set('drill');
    t.fixture.componentInstance.refuse.set(true);
    await t.update();
    const drill = t.el().querySelector<HTMLElement>('button.row[tabindex="0"]')!;
    drill.focus();
    drill.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true }));
    await t.update();
    expect(t.fixture.componentInstance.picked()).toBe('drill');
    expect(document.activeElement?.textContent?.trim(), 'focus stays with the selection').toBe(
      'drill',
    );
  });

  it('should leave the arrow keys alone on a group’s fold button', async () => {
    const t = await setup();
    const fold = t.all('.group-head .fold')[1];
    const down = new KeyboardEvent('keydown', {
      key: 'ArrowDown',
      bubbles: true,
      cancelable: true,
    });
    fold.dispatchEvent(down);
    await t.update();
    expect(down.defaultPrevented).toBe(false);
    expect(t.fixture.componentInstance.picked()).toBeNull();
  });

  it('should export what is shown as CSV, groups first and formulas made harmless', async () => {
    const t = await setup();
    t.fixture.componentInstance.rows.set([...TOOLS, { name: '=cmd()', kind: 'hand', uses: 2 }]);
    await t.update();
    let saved: Blob | null = null;
    vi.spyOn(URL, 'createObjectURL').mockImplementation((b) => {
      saved = b as Blob;
      return 'blob:x';
    });
    vi.spyOn(URL, 'revokeObjectURL').mockImplementation(() => undefined);
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    t.button('Export CSV').click();
    await t.update();
    const bytes = new Uint8Array(await saved!.arrayBuffer());
    expect([...bytes.slice(0, 3)], 'a byte order mark, so Excel reads UTF-8').toEqual([
      0xef, 0xbb, 0xbf,
    ]);
    const csv = new TextDecoder().decode(bytes);
    expect(csv).toBe(
      'Kind,Tool,Kind,Uses\r\n' +
        'power tools,drill,power,9\r\n' +
        'power tools,saw,power,1\r\n' +
        "hand tools,'=cmd(),hand,2\r\n" +
        'hand tools,awl,hand,4\r\n' +
        'hand tools,file,hand,—\r\n',
    );
  });
});
