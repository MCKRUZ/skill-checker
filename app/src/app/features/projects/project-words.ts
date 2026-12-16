import { ProjectInfo } from '../../core/project-models';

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
    p.skills_off.length ? count(p.skills_off.length, 'skill off', 'skills off') : '',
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

export interface ProjectSection {
  readonly recency: Recency;
  readonly title: string;
  readonly text: string;
  readonly projects: readonly ProjectInfo[];
}

/** The projects by how recently they were used, newest first (the engine's order) inside each. */
export function sections(projects: readonly ProjectInfo[], now = Date.now()): ProjectSection[] {
  return (['recent', 'older', 'none'] as const)
    .map((r) => ({
      recency: r,
      ...RECENCY_HEADINGS[r],
      projects: projects.filter((p) => recency(p, now) === r),
    }))
    .filter((s) => s.projects.length);
}

/** The file's name, from a full path. */
export function fileName(path: string): string {
  return path.split(/[\\/]/).slice(-2).join('\\');
}
