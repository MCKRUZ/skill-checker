import { GridColumn, NumberRange } from '../../shared/data-grid/grid-model';
import { SetupItem, SetupRow, SetupState, SetupView } from '../../core/setup-models';
import { outcomeRank } from '../insights/insight-words';
import { dollars, relativeTime, timeOf } from '../../shared/format';

export const STATE_TEXT: Readonly<Record<SetupState, string>> = {
  bad: 'Needs attention',
  warn: 'Worth a look',
  unknown: 'Not known yet',
  good: 'Fine',
};

const RANK: Readonly<Record<SetupState, number>> = { bad: 0, warn: 1, unknown: 2, good: 3 };

export const BASIS_TEXT: Readonly<Record<string, string>> = {
  measured: 'Measured from your logs',
  estimate: 'Estimate: about 4 characters per token',
  graded: 'From grades',
};

export const OUTCOME_TEXT: Readonly<Record<string, string>> = {
  fully_achieved: 'Done',
  mostly_achieved: 'Mostly done',
  partially_achieved: 'Partly done',
  not_achieved: 'Not done',
};

export const GRADED_BY_TEXT: Readonly<Record<string, string>> = {
  insights: '/insights',
  skillcheck: 'Graded here',
};

export interface Column {
  readonly key: string;
  readonly label: string;
  readonly kind?:
    | 'tokens'
    | 'dollars'
    | 'when'
    | 'ms'
    | 'seconds'
    | 'list'
    | 'mono'
    | 'outcome'
    | 'label'
    | 'skill';
}

const COLUMNS: Readonly<Record<string, readonly Column[]>> = {
  always_loaded: [
    { key: 'name', label: 'File' },
    { key: 'tokens', label: 'Tokens', kind: 'tokens' },
  ],
  server_text: [
    { key: 'name', label: 'Server or connector' },
    { key: 'tokens', label: 'Tokens', kind: 'tokens' },
  ],
  slow_hooks: [
    { key: 'event', label: 'Runs on' },
    { key: 'command', label: 'Command', kind: 'mono' },
    { key: 'runs', label: 'Runs' },
    { key: 'average_ms', label: 'Each', kind: 'ms' },
    { key: 'total_s', label: 'In all', kind: 'seconds' },
  ],
  sessions: [
    { key: 'title', label: 'Session' },
    { key: 'at', label: 'Last active', kind: 'when' },
    { key: 'cost', label: 'Cost', kind: 'dollars' },
    { key: 'flags', label: 'Why it stood out', kind: 'list' },
  ],
  done: [
    { key: 'title', label: 'Session' },
    { key: 'at', label: 'Last active', kind: 'when' },
    { key: 'cost', label: 'Cost', kind: 'dollars' },
    { key: 'outcome', label: 'Outcome', kind: 'outcome' },
    { key: 'friction', label: 'What got in the way', kind: 'label' },
    { key: 'graded_by', label: 'Graded by', kind: 'label' },
  ],
  missing_tools: [
    { key: 'name', label: 'Skill', kind: 'skill' },
    { key: 'tools', label: 'Tools it names', kind: 'list' },
    { key: 'why', label: 'Why' },
  ],
  governor: [
    { key: 'name', label: 'Setting', kind: 'label' },
    { key: 'value', label: 'Value' },
  ],
};

const UNUSED: readonly Column[] = [
  { key: 'name', label: 'Name' },
  { key: 'last_used', label: 'Last used', kind: 'when' },
];

export function columns(item: SetupItem): readonly Column[] {
  return COLUMNS[item.id] ?? (item.group === 'unused' ? UNUSED : []);
}

/** snake_case words from the engine, as plain words: "wrong_approach" -> "Wrong approach". */
export function plain(value: string): string {
  const words = value.replace(/_/g, ' ').trim();
  return words ? words[0].toUpperCase() + words.slice(1) : '';
}

export function cell(row: SetupRow, c: Column, now = Date.now()): string {
  const v = row[c.key];
  if (v === null || v === undefined || v === '') {
    return c.key === 'title'
      ? String(row['session'] ?? '').slice(0, 8)
      : c.kind === 'when'
        ? 'Never'
        : '';
  }
  switch (c.kind) {
    case 'tokens':
      return `${Number(v).toLocaleString('en-US')}`;
    case 'dollars':
      return dollars(Number(v));
    case 'when':
      return relativeTime(String(v), now);
    case 'ms':
      return Number(v) >= 1000 ? `${(Number(v) / 1000).toFixed(1)} s` : `${v} ms`;
    case 'seconds':
      return Number(v) >= 60 ? `${Math.round(Number(v) / 60)} min` : `${v} s`;
    case 'list':
      return Array.isArray(v) ? v.join('; ') : String(v);
    case 'outcome':
      return OUTCOME_TEXT[String(v)] ?? plain(String(v));
    case 'label':
      return GRADED_BY_TEXT[String(v)] ?? plain(String(v));
    default:
      return String(v);
  }
}

/** What a number is counted in, and the one-click ranges that suit it. */
const NUMBERS: Readonly<Record<string, { unit?: string; ranges?: readonly NumberRange[] }>> = {
  tokens: {
    unit: 'tokens',
    ranges: [
      { label: '1,000 or more', min: 1000, max: null },
      { label: '5,000 or more', min: 5000, max: null },
    ],
  },
  dollars: {
    unit: 'US dollars',
    ranges: [
      { label: '10 or more', min: 10, max: null },
      { label: '100 or more', min: 100, max: null },
    ],
  },
  ms: {
    unit: 'milliseconds',
    ranges: [
      { label: 'Half a second or more', min: 500, max: null },
      { label: '1 second or more', min: 1000, max: null },
    ],
  },
  seconds: {
    unit: 'seconds',
    ranges: [
      { label: '1 minute or more', min: 60, max: null },
      { label: '10 minutes or more', min: 600, max: null },
    ],
  },
  runs: {
    ranges: [
      { label: '100 or more', min: 100, max: null },
      { label: '1,000 or more', min: 1000, max: null },
    ],
  },
};
const CHOICES = ['label', 'event'];

/** An item's columns as its filters need them: the same words as the cells, with numbers and dates as themselves. */
export function filterColumns(item: SetupItem): readonly GridColumn<SetupRow>[] {
  return columns(item).map((c): GridColumn<SetupRow> => {
    const asks = c.kind ?? c.key;
    const base = { id: c.key, header: c.label, text: (row: SetupRow) => cell(row, c) };
    if (NUMBERS[asks]) {
      const value = (row: SetupRow) => {
        const v = row[c.key];
        return v === null || v === undefined || v === '' ? null : Number(v);
      };
      return { ...base, value, filter: 'number', ...NUMBERS[asks] };
    }
    if (c.kind === 'when') {
      const value = (row: SetupRow) => timeOf(row[c.key] as string | null | undefined);
      return { ...base, value, filter: 'date' };
    }
    if (c.kind === 'outcome') {
      const value = (row: SetupRow) => outcomeRank(String(row[c.key] ?? ''));
      return { ...base, value, filter: 'choice' };
    }
    return { ...base, value: base.text, filter: CHOICES.includes(asks) ? 'choice' : 'text' };
  });
}

export interface Group {
  readonly id: string;
  readonly title: string;
  readonly items: readonly SetupItem[];
  /** The worst state of its items. */
  readonly state: SetupState;
}

/** The page's groups in the engine's order, each with its items worst first; an empty group is left out. */
export function groups(view: SetupView): Group[] {
  return view.groups
    .map((g) => {
      const items = view.items
        .filter((i) => i.group === g.id)
        .sort((a, b) => RANK[a.state] - RANK[b.state]);
      return { ...g, items, state: items[0]?.state ?? 'unknown' };
    })
    .filter((g) => g.items.length);
}

export function counts(view: SetupView): Readonly<Record<SetupState, number>> {
  const n = { bad: 0, warn: 0, unknown: 0, good: 0 };
  for (const i of view.items) n[i.state]++;
  return n;
}

/** The worst items, for the Overview: needs attention first, then worth a look. */
export function alerts(view: SetupView, most = 2): SetupItem[] {
  return view.items
    .filter((i) => i.state === 'bad' || i.state === 'warn')
    .sort((a, b) => RANK[a.state] - RANK[b.state])
    .slice(0, most);
}

/** The Grade button's promise, in plain words. */
export function gradeLine(g: {
  ungraded: number;
  each_usd: number;
  per_run: number;
  limit_usd: number;
}): string {
  if (!g.ungraded) return 'Every recent session already has a grade.';
  const runs = Math.min(g.ungraded, g.per_run);
  return (
    `${g.ungraded} recent ${g.ungraded === 1 ? 'session has' : 'sessions have'} no grade. One press grades up to ` +
    `${runs}, newest first, at about ${dollars(g.each_usd)} each, and stops before ${dollars(g.limit_usd)}.`
  );
}
