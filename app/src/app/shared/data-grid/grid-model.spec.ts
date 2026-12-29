import { describe, expect, it } from 'vitest';
import {
  GridColumn,
  GridGrouper,
  columnGrouper,
  csvText,
  displayed,
  loadLayout,
  moved,
  saveLayout,
  selectedKey,
} from './grid-model';

interface Fruit {
  readonly name: string;
  readonly kind: string;
  readonly farm: string;
  readonly price: number | null;
}

const FRUIT: readonly Fruit[] = [
  { name: 'apple', kind: 'tree', farm: 'north', price: 2 },
  { name: 'cherry', kind: 'tree', farm: 'south', price: null },
  { name: 'melon', kind: 'vine', farm: 'north', price: 5 },
  { name: 'banana', kind: 'tree', farm: 'north', price: 1 },
];

const COLUMNS: readonly GridColumn<Fruit>[] = [
  { id: 'name', header: 'Name', value: (f) => f.name, filter: 'text', hideable: false },
  { id: 'farm', header: 'Farm', value: (f) => f.farm, filter: 'text' },
  {
    id: 'price',
    header: 'Price',
    value: (f) => f.price,
    filter: 'number',
    text: (f) => (f.price === null ? '—' : `$${f.price}`),
  },
];

const KINDS: GridGrouper<Fruit> = {
  id: 'kind',
  label: 'Kind',
  key: (f) => f.kind,
  order: ['vine', 'tree'],
  title: (k) => (k === 'tree' ? 'Grows on trees' : 'Grows on vines'),
  text: (k) => (k === 'tree' ? 'Picked from a ladder.' : ''),
};

const FARMS: GridGrouper<Fruit> = { id: 'farm', label: 'Farm', key: (f) => f.farm };

class MemoryStorage {
  readonly items = new Map<string, string>();
  getItem(k: string): string | null {
    return this.items.get(k) ?? null;
  }
  setItem(k: string, v: string): void {
    this.items.set(k, v);
  }
}

describe('grid groups', () => {
  it('should keep a grouper’s own order, and the rows’ order inside each group', () => {
    const items = displayed(FRUIT, [KINDS], new Set(), (f) => f.name);
    expect(items.map((i) => (i.kind === 'group' ? `[${i.title} ${i.count}]` : i.row.name))).toEqual(
      ['[Grows on vines 1]', 'melon', '[Grows on trees 3]', 'apple', 'cherry', 'banana'],
    );
  });

  it('should nest a second grouper inside the first, ordering unlisted keys A to Z', () => {
    const items = displayed(FRUIT, [KINDS, FARMS], new Set(), (f) => f.name);
    expect(items.map((i) => (i.kind === 'group' ? `${i.depth}:${i.title}` : i.row.name))).toEqual([
      '0:Grows on vines',
      '1:north',
      'melon',
      '0:Grows on trees',
      '1:north',
      'apple',
      'banana',
      '1:south',
      'cherry',
    ]);
  });

  it('should hide a closed group’s rows but still show and count the group', () => {
    const items = displayed(FRUIT, [KINDS], new Set(['kind=tree']), (f) => f.name);
    const tree = items.find((i) => i.kind === 'group' && i.value === 'tree');
    expect(tree).toMatchObject({ open: false, count: 3 });
    expect(
      items.filter((i) => i.kind === 'row').map((i) => (i.kind === 'row' ? i.row.name : '')),
    ).toEqual(['melon']);
  });

  it('should give rows with no key at a level no heading there, and keep their place', () => {
    const southOnly: GridGrouper<Fruit> = {
      id: 'south',
      label: 'South farm',
      key: (f) => (f.farm === 'south' ? 'south farm' : null),
    };
    const items = displayed(FRUIT, [KINDS, southOnly], new Set(), (f) => f.name);
    expect(items.map((i) => (i.kind === 'group' ? `${i.depth}:${i.title}` : i.row.name))).toEqual([
      '0:Grows on vines',
      'melon',
      '0:Grows on trees',
      'apple',
      'banana',
      '1:south farm',
      'cherry',
    ]);
    expect(csvText([COLUMNS[0]], [FRUIT[0], FRUIT[1]], [southOnly])).toBe(
      'South farm,Name\r\n,apple\r\nsouth farm,cherry\r\n',
    );
  });

  it('should give each row and heading the number of headings it sits under, so it indents by that', () => {
    const treesOnly: GridGrouper<Fruit> = {
      id: 'trees',
      label: 'Trees',
      key: (f) => (f.kind === 'tree' ? 'tree' : null),
    };
    const items = displayed(FRUIT, [treesOnly, FARMS], new Set(), (f) => f.name);
    expect(
      items.map((i) => `${i.level} ${i.kind === 'group' ? `[${i.title}]` : i.row.name}`),
    ).toEqual([
      '0 [north]',
      '1 melon',
      '0 [tree]',
      '1 [north]',
      '2 apple',
      '2 banana',
      '1 [south]',
      '2 cherry',
    ]);
  });

  it('should show no group rows when nothing groups the table', () => {
    expect(displayed(FRUIT, [], new Set(), (f) => f.name).every((i) => i.kind === 'row')).toBe(
      true,
    );
  });
});

describe('grouping by a column', () => {
  it('should name each group by the shown words and order them by value, missing last', () => {
    const g = columnGrouper(COLUMNS[2], FRUIT);
    expect(g.label).toBe('Price');
    const items = displayed(FRUIT, [g], new Set(), (f) => f.name);
    expect(
      items.filter((i) => i.kind === 'group').map((i) => (i.kind === 'group' ? i.title : '')),
    ).toEqual(['$1', '$2', '$5', '—']);
  });
});

describe('moving a column', () => {
  it('should land before the column it is dropped on going left, after it going right', () => {
    expect(moved(['a', 'b', 'c', 'd'], 'd', 'b')).toEqual(['a', 'd', 'b', 'c']);
    expect(moved(['a', 'b', 'c', 'd'], 'a', 'c')).toEqual(['b', 'c', 'a', 'd']);
    expect(moved(['a', 'b'], 'a', 'a')).toEqual(['a', 'b']);
    expect(moved(['a', 'b'], 'x', 'a')).toEqual(['a', 'b']);
  });
});

describe('grid layout memory', () => {
  const ids = ['name', 'farm', 'price'];

  it('should start from the defaults when nothing is saved or the record is damaged', () => {
    const storage = new MemoryStorage();
    expect(loadLayout(storage, 'fruit', ids)).toEqual({
      sizing: {},
      order: ids,
      hidden: [],
      groupBy: null,
      sort: null,
    });
    storage.setItem('skillcheck.grid.fruit', '{oops');
    expect(loadLayout(storage, 'fruit', ids).order).toEqual(ids);
  });

  it('should keep what is valid and drop what is not', () => {
    const storage = new MemoryStorage();
    storage.setItem(
      'skillcheck.grid.fruit',
      JSON.stringify({
        sizing: { farm: 180, price: -4, gone: 99, name: 'wide' },
        order: ['price', 'gone', 'name'],
        hidden: ['farm', 'gone', 7],
        groupBy: 'farm',
        sort: { id: 'price', desc: true },
      }),
    );
    expect(loadLayout(storage, 'fruit', ids)).toEqual({
      sizing: { farm: 180 },
      order: ['price', 'name', 'farm'],
      hidden: ['farm'],
      groupBy: 'farm',
      sort: { id: 'price', desc: true },
    });
  });

  it('should put a column added since the layout was saved in its own place, not at the end', () => {
    const storage = new MemoryStorage();
    storage.setItem('skillcheck.grid.fruit', JSON.stringify({ order: ['price', 'name'] }));
    expect(loadLayout(storage, 'fruit', ['why', 'name', 'farm', 'price']).order).toEqual([
      'why',
      'price',
      'name',
      'farm',
    ]);
  });

  it('should save and read back a layout', () => {
    const storage = new MemoryStorage();
    const layout = {
      sizing: { name: 240 },
      order: ['farm', 'name', 'price'],
      hidden: ['price'],
      groupBy: 'none',
      sort: null,
    };
    saveLayout(storage, 'fruit', layout);
    expect(loadLayout(storage, 'fruit', ids)).toEqual(layout);
  });
});

describe('grid CSV', () => {
  it('should write the shown columns with a header, quoting what needs it', () => {
    const rows = [{ name: 'a, "b"', kind: 'tree', farm: 'north\nside', price: 2 }];
    expect(csvText(COLUMNS, rows, [])).toBe('Name,Farm,Price\r\n"a, ""b""","north\nside",$2\r\n');
  });

  it('should never let a cell start a spreadsheet formula', () => {
    const rows = ['=HYPERLINK("x")', '+1', '-2', '@SUM(A1)', '\tx', '\rx'].map((name) => ({
      name,
      kind: '',
      farm: '',
      price: null,
    }));
    const lines = csvText([COLUMNS[0]], rows, []).split('\r\n').slice(1, -1);
    expect(lines).toEqual([
      '"\'=HYPERLINK(""x"")"',
      "'+1",
      "'-2",
      "'@SUM(A1)",
      '"\'\tx"',
      '"\'\rx"',
    ]);
  });

  it('should put each grouper’s title first, so the groups survive in the file', () => {
    expect(csvText([COLUMNS[0]], [FRUIT[2]], [KINDS])).toBe(
      'Kind,Name\r\nGrows on vines,melon\r\n',
    );
  });
});

describe('the row a detail pane shows', () => {
  it('should show the chosen row while the table shows it, otherwise the first row shown', () => {
    expect(selectedKey(['a', 'b'], 'b', false)).toBe('b');
    expect(selectedKey(['a', 'b'], 'z', false)).toBe('a');
    expect(selectedKey(['a', 'b'], null, false)).toBe('a');
    expect(selectedKey([], 'b', false)).toBeNull();
  });

  it('should hold the chosen row while the pane has unsaved input, even when the table hides it', () => {
    expect(selectedKey(['a'], 'b', true), 'a sort, search or filter can’t move unsaved input').toBe(
      'b',
    );
    expect(selectedKey([], 'b', true)).toBe('b');
    expect(selectedKey(['a'], null, true), 'nothing chosen: nothing to hold').toBe('a');
  });
});
