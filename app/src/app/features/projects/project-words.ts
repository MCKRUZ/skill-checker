import { ProjectInfo } from '../../core/project-models';
import { GridColumn, GridGrouper } from '../../shared/data-grid/grid-model';

const DAY = 86_400_000;

export type Recency = 'recent' | 'older' | 'none';

export const RECENCY_HEADINGS: Readonly<Record<Recency, { title: string; text: string }>> = {
  recent: {
    title: 'Used in the last 30 days',
    text: 'Claude Code wrote a session log for these lately.',
  },
  older: { title: 'Used before that', text: 'Their newest session log is older than 30 days.' },
  none: {
    title: 'No session logs kept',
    text: 'Claude Code remembers these folders but keeps no session logs for them; it deletes old logs.',
  },
};

export function recency(p: ProjectInfo, now = Date.now()): Recency {
  if (!p.last_used) return 'none';
  return now - Date.parse(p.last_used) <= 30 * DAY ? 'recent' : 'older';
}

/** "today", "yesterday", "5 days ago", or the date. */
export function whenText(iso: string | null, now = Date.now()): string {
  if (!iso) return 'No session logs kept';
  const at = new Date(iso);
  const days = Math.floor((startOfDay(now) - startOfDay(at.getTime())) / DAY);
  if (days <= 0) return 'Today';
  if (days === 1) return 'Yesterday';
  if (days < 30) return `${days} days ago`;
  return at.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });
}

function startOfDay(t: number): number {
  const d = new Date(t);
  d.setHours(0, 0, 0, 0);
  return d.getTime();
}

function count(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** What loads only here: its own skills and plugins, and the tool servers that start here. */
export function loadsLine(p: ProjectInfo): string {
  const parts = [
    p.skills.length ? count(p.skills.length, 'own skill', 'own skills') : '',
    p.plugins_own.length ? count(p.plugins_own.length, 'own plugin', 'own plugins') : '',
    count(p.servers_on.length, 'MCP server', 'MCP servers'),
  ];
  return parts.filter(Boolean).join(' · ');
}

/** How it differs from your setup everywhere else; '' when it doesn't. */
export function differsLine(p: ProjectInfo): string {
  const off = p.plugins_differ.filter((d) => !d.on).length;
  const on = p.plugins_differ.length - off;
  return [
    p.skills_on.length ? count(p.skills_on.length, 'skill on', 'skills on') : '',
    p.skills_off.length ? count(p.skills_off.length, 'skill off', 'skills off') : '',
    p.skills_user.length ? count(p.skills_user.length, 'skill user-only', 'skills user-only') : '',
    off ? count(off, 'plugin off', 'plugins off') : '',
    on ? count(on, 'plugin on', 'plugins on') : '',
  ]
    .filter(Boolean)
    .join(' · ');
}

export function matchesSearch(p: ProjectInfo, text: string): boolean {
  const t = text.trim().toLowerCase();
  if (!t) return true;
  return [p.name, p.path, ...p.skills, ...p.servers_on].some((v) => v.toLowerCase().includes(t));
}

/** How many skills and plugins are switched differently here than everywhere else. */
function differences(p: ProjectInfo): number {
  return p.skills_on.length + p.skills_off.length + p.skills_user.length + p.plugins_differ.length;
}

/** The table's columns. "Last used" and "Differs here" put the most recent and the most different first. */
export function projectColumns(): GridColumn<ProjectInfo>[] {
  return [
    {
      id: 'name',
      header: 'Project',
      value: (p) => p.name,
      filter: 'text',
      size: 300,
      minSize: 140,
      hideable: false,
      groupable: false,
    },
    {
      id: 'last',
      header: 'Last used',
      value: (p) => (p.last_used ? Date.parse(p.last_used) : null),
      text: (p) => whenText(p.last_used),
      filter: 'date',
      firstDir: 'desc',
      fold: 'wide',
      size: 150,
    },
    {
      id: 'differs',
      header: 'Differs here',
      value: differences,
      text: (p) => differsLine(p) || 'Nothing',
      filter: 'number',
      firstDir: 'desc',
      size: 220,
    },
  ];
}

const TONES: Readonly<Record<Recency, string>> = { recent: 'green', older: 'blue', none: '' };

/** The page's own grouping: how recently each was used, newest first (the engine's order) inside each. */
export const PROJECT_GROUPERS: readonly GridGrouper<ProjectInfo>[] = [
  {
    id: 'recency',
    label: 'How recently used',
    key: (p) => recency(p),
    order: ['recent', 'older', 'none'],
    title: (k) => RECENCY_HEADINGS[k as Recency]?.title ?? k,
    text: (k) => RECENCY_HEADINGS[k as Recency]?.text ?? '',
    tone: (k) => TONES[k as Recency] ?? '',
  },
];

/** The file's name, from a full path. */
export function fileName(path: string): string {
  return path.split(/[\\/]/).slice(-2).join('\\');
}
