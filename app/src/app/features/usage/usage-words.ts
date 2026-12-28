/** Words and numbers for the Usage page: tokens, dollars at API prices, models, days and hours. */
import { DayRange, DayTotal, HourTotal, SessionRow, TokenTotal } from '../../core/token-models';

export const RANGES: readonly { readonly days: DayRange; readonly label: string }[] = [
  { days: 7, label: '7 days' },
  { days: 30, label: '30 days' },
  { days: 90, label: '90 days' },
  { days: 365, label: 'Year' },
  { days: 0, label: 'All time' },
];

/** How every cost, token and reply filter on the Usage page asks, whatever it is a column of. */
export const COST_FILTER = {
  filter: 'number',
  unit: 'US dollars',
  ranges: [
    { label: 'Under 1', min: null, max: 0.9999 },
    { label: '10 or more', min: 10, max: null },
    { label: '100 or more', min: 100, max: null },
  ],
} as const;
export const TOKEN_FILTER = {
  filter: 'number',
  unit: 'tokens',
  ranges: [
    { label: '1 million or more', min: 1_000_000, max: null },
    { label: '100 million or more', min: 100_000_000, max: null },
  ],
} as const;
export const REPLY_FILTER = {
  filter: 'number',
  ranges: [
    { label: '100 or more', min: 100, max: null },
    { label: '1,000 or more', min: 1000, max: null },
  ],
} as const;

const COMPACT = new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 });
const WHOLE = new Intl.NumberFormat('en-US', { maximumFractionDigits: 0 });
const CENTS = new Intl.NumberFormat('en-US', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const FAMILIES = ['fable', 'mythos', 'opus', 'sonnet', 'haiku'];

export function rangeText(days: DayRange): string {
  return days === 0 ? 'all time' : days === 365 ? 'the last year' : `the last ${days} days`;
}

/** Dollars as a person reads them: cents below $100, whole dollars above. */
export function dollars(n: number): string {
  if (n <= 0) return '$0';
  if (n < 0.01) return 'under 1¢';
  return n < 100 ? `$${CENTS.format(n)}` : `$${WHOLE.format(n)}`;
}

/** Dollars in four characters or so, for the sidebar. */
export function shortDollars(n: number): string {
  if (n <= 0) return '$0';
  if (n < 1) return `${Math.max(1, Math.round(n * 100))}¢`;
  return n < 1000 ? `$${WHOLE.format(n)}` : `$${COMPACT.format(n)}`;
}

export function tokenCount(n: number): string {
  return n < 1000 ? WHOLE.format(n) : COMPACT.format(n);
}

export function bytesText(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${Math.round(n / 1e6)} MB`;
  return `${Math.max(1, Math.round(n / 1e3))} KB`;
}

/** "claude-opus-5-5" as "Opus 5.5"; a dated id as its model; anything else as logged. */
export function modelName(id: string): string {
  const m = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?$/.exec(id);
  if (!m || !FAMILIES.includes(m[1])) return id;
  const family = m[1][0].toUpperCase() + m[1].slice(1);
  return `${family} ${m[2]}${m[3] ? '.' + m[3] : ''}`;
}

export function percent(part: number, whole: number): string {
  if (!whole || !part) return '0%';
  const p = (part / whole) * 100;
  return p < 1 ? 'under 1%' : `${Math.round(p)}%`;
}

/** The kinds of token in a total, largest first as Claude Code's use usually runs. */
export function breakdown(
  t: TokenTotal,
): readonly { readonly label: string; readonly value: number }[] {
  return [
    { label: 'Read from the cache', value: t.cache_read },
    { label: 'Written to the cache', value: t.cache_5m + t.cache_1h },
    { label: 'New input', value: t.input },
    { label: 'Written by Claude', value: t.output },
  ];
}

/** Of everything Claude read, how much came from the cache. */
export function cacheShare(t: TokenTotal): string {
  return percent(t.cache_read, t.cache_read + t.cache_5m + t.cache_1h + t.input);
}

export function unpricedNote(t: TokenTotal): string {
  if (!t.unpriced) return '';
  return `${tokenCount(t.unpriced)} tokens from models without a listed price are not in the cost.`;
}

export function dayLabel(day: string): string {
  const [, m, d] = day.split('-').map(Number);
  return m && d ? `${MONTHS[m - 1]} ${d}` : day;
}

export function hourLabel(hour: number): string {
  const h = hour % 12 === 0 ? 12 : hour % 12;
  return `${h} ${hour < 12 ? 'am' : 'pm'}`;
}

function iso(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

const EMPTY: Omit<DayTotal, 'day'> = {
  input: 0,
  output: 0,
  cache_read: 0,
  cache_5m: 0,
  cache_1h: 0,
  tokens: 0,
  replies: 0,
  cost: 0,
  unpriced: 0,
};

/**
 * Every day of the window, the quiet ones too, so the chart's gaps are real days. All time starts at the first day
 * with a reply.
 */
export function everyDay(
  rows: readonly DayTotal[],
  days: DayRange,
  today = new Date(),
): DayTotal[] {
  const byDay = new Map(rows.map((r) => [r.day, r]));
  const end = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const count =
    days > 0
      ? days
      : rows.length
        ? Math.round((end.getTime() - Date.parse(rows[0].day + 'T00:00:00')) / 86_400_000) + 1
        : 0;
  return Array.from({ length: Math.max(count, 0) }, (_, i) => {
    const d = new Date(end.getFullYear(), end.getMonth(), end.getDate() - (count - 1 - i));
    const day = iso(d);
    return byDay.get(day) ?? { ...EMPTY, day };
  });
}

/** The hour with the most replies, or null when there are none. */
export function busiestHour(hours: readonly HourTotal[]): HourTotal | null {
  return hours.reduce<HourTotal | null>(
    (best, h) => (h.replies > (best?.replies ?? 0) ? h : best),
    null,
  );
}

export function sessionName(s: Pick<SessionRow, 'title' | 'session'>): string {
  return s.title || `Session ${s.session.slice(0, 8)}`;
}

export function projectName(p: { readonly project: string; readonly name: string }): string {
  if (p.name) return p.name;
  if (!p.project) return 'No project folder';
  return p.project.split(/[\\/]/).filter(Boolean).pop() ?? p.project;
}

/** How long a session ran, first reply to last. */
export function lasted(first: string, last: string): string {
  const ms = Date.parse(last) - Date.parse(first);
  if (!(ms >= 0)) return '';
  const minutes = Math.round(ms / 60_000);
  if (minutes < 1) return 'under a minute';
  if (minutes < 60) return `${minutes} min`;
  const hours = minutes / 60;
  return hours < 48 ? `${hours.toFixed(hours < 10 ? 1 : 0)} h` : `${Math.round(hours / 24)} days`;
}

/** A local date and time, short. */
export function whenText(at: string): string {
  const t = new Date(at);
  if (Number.isNaN(t.getTime())) return '';
  const [hour, half] = hourLabel(t.getHours()).split(' ');
  const minutes = String(t.getMinutes()).padStart(2, '0');
  return `${MONTHS[t.getMonth()]} ${t.getDate()}, ${hour}:${minutes} ${half}`;
}
