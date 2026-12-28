import {
  ProfileChange,
  ProfileItem,
  ProfileItemView,
  ProfileKind,
  ProfileSummary,
} from '../../core/profile-models';
import { GridColumn, GridSort } from '../../shared/data-grid/grid-model';
import { relativeTime } from '../../shared/format';

/** The order a profile shows its switches in, which is also the order it applies them in. */
export const KINDS: readonly ProfileKind[] = ['skill', 'server', 'plugin'];

export const KIND_WORDS: Readonly<
  Record<ProfileKind, { one: string; many: string; title: string }>
> = {
  skill: { one: 'skill', many: 'skills', title: 'Skills' },
  server: { one: 'MCP server', many: 'MCP servers', title: 'MCP servers' },
  plugin: { one: 'plugin', many: 'plugins', title: 'Plugins' },
};

/** How many switches the detail shows in one kind before “Show all”. */
export const SHOWN = 100;

export const EVERYWHERE = 'everywhere';

export function count(n: number, one: string, many: string): string {
  return `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`;
}

/** “3 skills · 6 plugins”: the kinds it holds, in apply order, leaving out the ones it has none of. */
export function countsText(p: Pick<ProfileSummary, 'counts'>): string {
  const parts = KINDS.filter((k) => p.counts[k]).map((k) =>
    count(p.counts[k], KIND_WORDS[k].one, KIND_WORDS[k].many),
  );
  return parts.length ? parts.join(' · ') : 'No switches';
}

export function placeText(p: Pick<ProfileSummary, 'scope' | 'place'>): string {
  return p.scope === EVERYWHERE ? 'Everywhere' : `In ${p.place}`;
}

export type Turn = 'on' | 'user' | 'off';

export const TURN_WORDS: Readonly<Record<Turn, string>> = {
  on: 'On',
  user: 'User-only',
  off: 'Off',
};

/** The state a profile's switch asks for. */
export function turnOf(i: Pick<ProfileItem, 'on' | 'user_only'>): Turn {
  return i.on ? 'on' : i.user_only ? 'user' : 'off';
}

/** The switch one press on: a skill goes on, user-only, off; a plugin or server has only on and off. */
export function turned(i: ProfileItemView): ProfileItemView {
  const now = turnOf(i);
  const next: Turn = now === 'off' ? 'on' : now === 'on' && i.kind === 'skill' ? 'user' : 'off';
  return {
    ...i,
    on: next === 'on',
    user_only: next === 'user',
    change: i.now !== null && i.now !== next,
  };
}

/** How a switch stands against the profile: matches, differs now, or can't be found. */
export function itemState(i: ProfileItemView): { tone: string; text: string } {
  if (i.now === null) return { tone: 'warn', text: 'Not found now' };
  if (i.now === 'mixed') return { tone: 'warn', text: 'Now on in some projects only' };
  if (i.change) return { tone: 'warn', text: `Now ${TURN_WORDS[i.now].toLowerCase()}` };
  return { tone: 'quiet', text: '' };
}

/** What one change does, in words. */
export function changeText(c: Pick<ProfileChange, 'kind' | 'label' | 'on' | 'user_only'>): string {
  const turn = turnOf(c);
  const to = turn === 'user' ? 'to user-only' : turn;
  return `Switch the ${KIND_WORDS[c.kind].one} ${c.label} ${to}`;
}

export interface KindSection {
  readonly kind: ProfileKind;
  readonly title: string;
  readonly items: readonly ProfileItemView[];
}

/** The switches by kind, filtered by label, each kind's in name order; kinds with none are left out. */
export function sections(items: readonly ProfileItemView[], text: string): KindSection[] {
  const t = text.trim().toLowerCase();
  return KINDS.map((kind) => ({
    kind,
    title: KIND_WORDS[kind].title,
    items: items
      .filter((i) => i.kind === kind && (!t || i.label.toLowerCase().includes(t)))
      .sort((a, b) => a.label.localeCompare(b.label)),
  })).filter((s) => s.items.length);
}

/** The profiles A to Z, as the engine keeps them; a tie keeps the older id first. */
export function inNameOrder(profiles: readonly ProfileSummary[]): ProfileSummary[] {
  return [...profiles].sort((a, b) => a.name.localeCompare(b.name) || a.id.localeCompare(b.id));
}

/** The table opens sorted by name, A to Z. */
export const PROFILE_SORT: GridSort = { id: 'name', desc: false };

/**
 * The table's columns. Each sorts either way; the first click goes names A to Z, the most switches first and
 * the latest apply first. A profile never applied sorts last either way.
 */
export function profileColumns(now = Date.now()): GridColumn<ProfileSummary>[] {
  return [
    {
      id: 'name',
      header: 'Profile',
      value: (p) => p.name,
      filter: 'text',
      size: 260,
      minSize: 140,
      hideable: false,
      groupable: false,
    },
    { id: 'where', header: 'Where', value: placeText, filter: 'choice', fold: 'wide', size: 160 },
    {
      id: 'switches',
      header: 'Switches',
      value: (p) => KINDS.reduce((n, k) => n + p.counts[k], 0),
      text: countsText,
      filter: 'number',
      firstDir: 'desc',
      fold: 'wide',
      size: 220,
    },
    {
      id: 'applied',
      header: 'Last applied',
      value: (p) => (p.applied_at ? Date.parse(p.applied_at) : null),
      text: (p) => (p.applied_at ? relativeTime(p.applied_at, now) : 'Never'),
      filter: 'date',
      align: 'end',
      firstDir: 'desc',
      fold: 'roomy',
      size: 120,
    },
  ];
}

/** “2 switches differ from now” for the detail's head; '' when it matches. */
export function differsText(items: readonly ProfileItemView[]): string {
  const n = items.filter((i) => i.change).length;
  return n ? `${count(n, 'switch differs', 'switches differ')} from what is on now.` : '';
}

/** A name as the engine will keep it: spaces squeezed, 1 to 80 characters. '' when it is fine. */
export function nameProblem(name: string): string {
  const n = name.trim().replace(/\s+/g, ' ');
  return n && n.length <= 80 ? '' : 'Give the profile a name of up to 80 characters.';
}
