import { Server, ServerState } from '../../core/server-models';
import { ProjectNames, projectName, rank, testFailed, tokenText } from './server-words';

/**
 * One MCP server as Matt thinks of it: every copy that shares a name, wherever it is set up
 * (yours for every project, one project's shared file, this PC only, a plugin).
 */
export interface ServerGroup {
  readonly name: string;
  /** Most urgent first, then the copy on in the most projects. */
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

/** Copies grouped by name; rows sorted by their most urgent copy, then by name. */
export function groupServers(servers: readonly Server[]): ServerGroup[] {
  const byKey = new Map<string, Server[]>();
  servers.forEach((s) => byKey.set(s.name, [...(byKey.get(s.name) ?? []), s]));
  return [...byKey.entries()]
    .map(([name, copies]) => ({
      name,
      copies: [...copies].sort(
        (a, b) => rank(a) - rank(b) || onCount(b) - onCount(a) || a.key.localeCompare(b.key),
      ),
    }))
    .sort((a, b) => rank(a.copies[0]) - rank(b.copies[0]) || a.name.localeCompare(b.name));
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

/** The approvals waiting on Matt; '' when there are none. */
export function needsYou(group: ServerGroup, names: ProjectNames): string {
  const waiting = projectsIn(group, 'pending');
  if (!waiting.size) return '';
  const where = waiting.size === 1 ? byName(waiting, names)[0] : `${waiting.size} projects`;
  return `Approve or reject in ${where}`;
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

/** Context at session start from the first copy with a working test. */
export function groupCost(group: ServerGroup): { text: string; failed: boolean } {
  const ok = group.copies.find((c) => c.test?.status === 'ok');
  if (ok?.test) return { text: tokenText(ok.test.loaded), failed: false };
  if (group.copies.some(testFailed)) return { text: 'Test failed', failed: true };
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
