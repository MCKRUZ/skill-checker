import { Server, ServerState } from '../../core/server-models';
import { ProjectNames, projectName, rank, testFailed, tokenText } from './server-words';

/**
 * One MCP server as Matt thinks of it: every copy that shares a name, wherever it is set up
 * (yours for every project, one project's shared file, this PC only, a plugin).
 */
export interface ServerGroup {
  readonly name: string;
  /** The copy on in the most projects first (the one shown and tested by default), then the most urgent. */
  readonly copies: readonly Server[];
}

function onCount(s: Server): number {
  return Object.values(s.states).filter((v) => v === 'on').length;
}

function projectsIn(group: ServerGroup, state: ServerState): Set<string> {
  return new Set(
    group.copies.flatMap((c) =>
      Object.entries(c.states)
        .filter(([, v]) => v === state)
        .map(([path]) => path),
    ),
  );
}

function byName(paths: Iterable<string>, names: ProjectNames): string[] {
  return [...paths].map((p) => projectName(p, names)).sort((a, b) => a.localeCompare(b));
}

function urgency(group: ServerGroup): number {
  return Math.min(...group.copies.map(rank));
}

/** Copies grouped by name; rows sorted by their most urgent copy, then by name. */
export function groupServers(servers: readonly Server[]): ServerGroup[] {
  const byKey = new Map<string, Server[]>();
  servers.forEach((s) => byKey.set(s.name, [...(byKey.get(s.name) ?? []), s]));
  return [...byKey.entries()]
    .map(([name, copies]) => ({
      name,
      copies: [...copies].sort(
        (a, b) => onCount(b) - onCount(a) || rank(a) - rank(b) || a.key.localeCompare(b.key),
      ),
    }))
    .sort((a, b) => urgency(a) - urgency(b) || a.name.localeCompare(b.name));
}

/** The projects where Claude Code starts this server, whichever copy it uses there. */
export function runsIn(group: ServerGroup, names: ProjectNames): string {
  const on = projectsIn(group, 'on');
  if (!on.size) {
    const states = new Set(group.copies.flatMap((c) => Object.values(c.states)));
    return states.size === 1 && states.has('plugin_off') ? 'Nowhere: its plugin is off' : 'Nowhere';
  }
  if (names.size && on.size >= names.size) return 'Every project';
  if (on.size <= 2) return byName(on, names).join(' and ');
  return `${on.size} of ${names.size} projects`;
}

/** One line of the Needs you column. */
export interface Ask {
  readonly text: string;
  /** Nothing of this server runs in those projects until Matt decides. */
  readonly urgent: boolean;
}

/**
 * The approvals waiting on Matt. Where one of his own copies already runs (Claude Code uses it until the project's
 * copy is approved), the question is optional, so it is worded gently and kept apart from the urgent ones.
 */
export function needsYou(group: ServerGroup, names: ProjectNames): Ask[] {
  const waiting = projectsIn(group, 'pending');
  const on = projectsIn(group, 'on');
  const covered = [...waiting].filter((p) => on.has(p));
  const bare = [...waiting].filter((p) => !on.has(p));
  const asks: Ask[] = [];
  if (bare.length) {
    const where = bare.length === 1 ? byName(bare, names)[0] : `${bare.length} projects`;
    asks.push({ text: `Approve or reject in ${where}`, urgent: true });
  }
  if (covered.length) {
    const where =
      covered.length <= 2 ? byName(covered, names).join(' and ') : `${covered.length} projects`;
    const own = covered.length === 1 ? 'it has its own waiting' : 'each has its own waiting';
    asks.push({ text: `Your copy runs in ${where}; ${own}`, urgent: false });
  }
  return asks;
}

/** Problems (problem notes and failed tests) and review notes across every copy. */
export function groupNotes(group: ServerGroup): {
  problems: number;
  reviews: number;
  text: string;
} {
  const notes = group.copies.flatMap((c) => c.notes);
  const problems =
    notes.filter((n) => n.level === 'problem').length + group.copies.filter(testFailed).length;
  const reviews = notes.length - notes.filter((n) => n.level === 'problem').length;
  const text = [
    problems ? `${problems} ${problems === 1 ? 'problem' : 'problems'}` : '',
    reviews ? `${reviews} to review` : '',
  ]
    .filter(Boolean)
    .join(', ');
  return { problems, reviews, text };
}

/** Which heading a server sits under in the By status view. */
export type ServerStatus = 'needs' | 'running' | 'idle';

/** The headings in the order shown, with what each one holds. */
export const STATUS_HEADINGS: readonly { status: ServerStatus; title: string; text: string }[] = [
  {
    status: 'needs',
    title: 'Needs you',
    text: 'A project runs none of it until you approve or reject, or something is wrong.',
  },
  { status: 'running', title: 'Running', text: 'Starts in at least one project.' },
  {
    status: 'idle',
    title: 'Not running',
    text: 'Starts in no project: turned off, rejected, or its plugin is off.',
  },
];

/**
 * Needs you wins over Running: a server waiting in one project with nothing else to run there needs a decision
 * even while it runs in the others. Optional approvals (your copy runs meanwhile) and review notes don't count.
 */
export function statusOf(group: ServerGroup): ServerStatus {
  const on = projectsIn(group, 'on');
  const bare = [...projectsIn(group, 'pending')].some((p) => !on.has(p));
  if (bare || groupNotes(group).problems) return 'needs';
  return on.size ? 'running' : 'idle';
}

/** Context at session start from the first running copy with a working test (any copy, if none runs). */
export function groupCost(group: ServerGroup): { text: string; failed: boolean } {
  // A copy that runs nowhere says nothing about sessions while another copy runs: its command differs.
  const running = group.copies.filter((c) => onCount(c) > 0);
  const counted = running.length ? running : group.copies;
  const ok = counted.find((c) => c.test?.status === 'ok');
  if (ok?.test) return { text: tokenText(ok.test.loaded), failed: false };
  if (counted.some(testFailed)) return { text: 'Test failed', failed: true };
  return { text: 'Not tested yet', failed: false };
}

/** Where one copy is set up, in plain words. */
export function copyLabel(s: Server, names: ProjectNames): string {
  const project = s.project ? projectName(s.project, names) : '';
  switch (s.scope) {
    case 'user':
      return 'Yours, for every project';
    case 'local':
      return `Just for ${project}, on this PC`;
    case 'project':
      return `Shared in ${project}’s .mcp.json`;
    case 'plugin':
      return `From the ${s.plugin} plugin`;
  }
}
