import {
  Server,
  ServerAbout,
  ServerAction,
  ServerChange,
  ServerState,
  ServerTest,
  ServerTestStatus,
  ServerTransport,
} from '../../core/server-models';
import { folderName } from '../../shared/origin-tags';
import { undoable } from '../../shared/reorg';

/** Project path to its display name, from `servers.list`. */
export type ProjectNames = ReadonlyMap<string, string>;

export const stateWords: Readonly<Record<ServerState, string>> = {
  on: 'On',
  off: 'Off here',
  pending: 'Waiting for your approval',
  rejected: 'Rejected',
  shadowed: 'Another copy starts instead',
  plugin_off: 'Its plugin is off here',
};

export const testWords: Readonly<Record<ServerTestStatus, string>> = {
  ok: 'Works',
  failed: 'Failed',
  needs_sign_in: 'Needs you to sign in',
  timed_out: 'No answer within 10 s',
};

/** A token estimate as "~850 tokens", "~1.2k tokens", "~12k tokens". */
export function tokenText(n: number): string {
  if (n < 1000) return `~${Math.round(n)} tokens`;
  const k = n < 10000 ? Math.round(n / 100) / 10 : Math.round(n / 1000);
  return `~${k}k tokens`;
}

/** Whether a server's last test failed in any way (never tested is not a failure). */
export function testFailed(s: Server): boolean {
  return !!s.test && s.test.status !== 'ok';
}

/** What servers on in one project add at session start, from their last working test. */
export function projectCost(
  servers: readonly Server[],
  project: string,
): { tokens: number; measured: number; unmeasured: number } {
  const on = servers.filter((s) => s.states[project] === 'on');
  const measured = on.filter((s) => s.test?.status === 'ok');
  return {
    tokens: measured.reduce((n, s) => n + (s.test?.loaded ?? 0), 0),
    measured: measured.length,
    unmeasured: on.length - measured.length,
  };
}

export function projectName(path: string, names: ProjectNames): string {
  return names.get(path) ?? folderName(path);
}

function lower(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}

/** How far a server reaches: "on everywhere", "on in 3 of 7", "on in alpha", … */
export function reachLine(server: Server, names: ProjectNames): string {
  const all = Object.entries(server.states);
  const counted = all.filter(([, s]) => s !== 'shadowed');
  const on = counted.filter(([, s]) => s === 'on').length;
  if (server.project != null && counted.length === 1) {
    const [path, state] = counted[0];
    const words = state === 'on' ? 'on' : state === 'off' ? 'off' : lower(stateWords[state]);
    return `${words} in ${projectName(path, names)}`;
  }
  if (!counted.length) return all.length ? 'another copy starts instead' : 'not in any project yet';
  if (on === counted.length) return 'on everywhere';
  if (on === 0) {
    const shared = new Set(counted.map(([, s]) => s));
    const [only] = shared;
    return shared.size === 1 && only !== 'off' ? lower(stateWords[only]) : 'off everywhere';
  }
  return `on in ${on} of ${counted.length}`;
}

/** What one project's row offers: on→turn off, off→turn on, waiting or rejected in its own project→approve. */
export function rowAction(server: Server, path: string, state: ServerState): ServerAction | null {
  if (state === 'on') return 'off';
  if (state === 'off') return 'on';
  const own = server.scope === 'project' && server.project === path;
  return own && (state === 'pending' || state === 'rejected') ? 'approve' : null;
}

/** One line in the NEEDS ATTENTION box: a real problem, never a waiting approval (that has its own column). */
export interface AttentionItem {
  readonly key: string;
  readonly name: string;
  readonly text: string;
}

export function problems(servers: readonly Server[]): AttentionItem[] {
  return servers.flatMap((s) => [
    ...s.notes
      .filter((n) => n.level === 'problem')
      .map((n) => ({ key: s.key, name: s.name, text: n.text })),
    ...(s.test && s.test.status !== 'ok'
      ? [{ key: s.key, name: s.name, text: `Last connection test: ${testWords[s.test.status]}` }]
      : []),
  ]);
}

export function reviewCount(servers: readonly Server[]): number {
  return servers.reduce((n, s) => n + s.notes.filter((x) => x.level === 'review').length, 0);
}

/** How urgent a server is: 0 problem, 1 waiting for approval, 2 review notes, 3 nothing. */
export function rank(s: Server): number {
  if (testFailed(s) || s.notes.some((n) => n.level === 'problem')) return 0;
  if (Object.values(s.states).includes('pending')) return 1;
  if (s.notes.some((n) => n.level === 'review')) return 2;
  return 3;
}

/** Problems first, then servers waiting for approval, then ones with review notes, then by name. */
export function sortServers(servers: readonly Server[]): Server[] {
  return [...servers].sort(
    (a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name) || a.key.localeCompare(b.key),
  );
}

const TRANSPORT_WORDS: Readonly<Record<ServerTransport, string>> = {
  stdio: 'Runs a program on this PC (stdio)',
  http: 'Talks to a web address (HTTP)',
  sse: 'Talks to a web address (SSE)',
};

export function transportWords(transport: ServerTransport): string {
  return TRANSPORT_WORDS[transport];
}

/** The rows of one switch, shown as one line of history. */
export interface ChangeBatch {
  readonly id: string;
  readonly text: string;
  readonly at: string;
  readonly undone: boolean;
  /** Any row of the batch; undoing it undoes the whole batch. */
  readonly changeId: string;
  readonly rows: readonly ServerChange[];
}

export function batchKey(c: ServerChange): string {
  return c.batch ?? c.id;
}

function verb(rows: readonly ServerChange[]): string {
  const has = (section: ServerChange['section'], after: boolean) =>
    rows.some((r) => r.section === section && r.after === after);
  if (has('mcp.approved', true)) return 'Approved';
  if (has('mcp.rejected', true)) return 'Rejected';
  if (has('mcp.off', true)) return 'Turned off';
  if (has('mcp.off', false)) return 'Turned on';
  if (has('mcp.approved', false)) return 'Approval taken back';
  return 'Rejection taken back';
}

function where(rows: readonly ServerChange[], names: ProjectNames): string {
  const projects = [...new Set(rows.map((r) => r.project))];
  return projects.length === 1
    ? ` in ${projectName(projects[0], names)}`
    : ` in ${projects.length} projects`;
}

/** History rows grouped by batch, newest first, each worded as one switch. */
export function batchSummary(rows: readonly ServerChange[], names: ProjectNames): ChangeBatch[] {
  const groups = new Map<string, ServerChange[]>();
  rows.forEach((r) => groups.set(batchKey(r), [...(groups.get(batchKey(r)) ?? []), r]));
  return [...groups.entries()].map(([id, group]) => {
    const undone = group.every((r) => !!r.undone_at);
    const text = `${verb(group)}${where(group, names)}`;
    return {
      id,
      text: undone ? `${text} (undone)` : text,
      at: group[0].at,
      undone,
      changeId: group[0].id,
      rows: group,
    };
  });
}

/** The batch Undo would reverse: the newest one still in effect, or '' when none is. */
export function liveBatch(rows: readonly ServerChange[]): string {
  const live = undoable(rows);
  return live ? batchKey(live) : '';
}

/** A server's name in pieces that end after each colon, so a long `plugin:x:y` name wraps there, never mid-word. */
export function nameParts(name: string): string[] {
  return name.split(/(?<=:)/);
}

/** Where a description of what a server does came from, in plain words. */
export function aboutSource(a: ServerAbout): string {
  switch (a.source) {
    case 'claude':
      return 'Claude’s summary of its tools';
    case 'server':
      return 'In its own words, from its last test';
    case 'package':
      return `From its package, ${a.name}`;
    case 'npm':
      return `From its npm page, ${a.name}`;
    case 'plugin':
      return (a.shared ?? 0) > 1
        ? `The ${a.name} plugin’s description, shared by its ${a.shared} servers`
        : `From the ${a.name} plugin`;
  }
}

/** The line a list shows under a server's name: its best description, marked when it describes a whole plugin. */
export function aboutLine(about: readonly ServerAbout[]): string {
  const a = about[0];
  if (!a) return '';
  return a.source === 'plugin' && (a.shared ?? 0) > 1 ? `Part of the ${a.name} plugin: ${a.text}` : a.text;
}

/** After a working test with no summary by Claude: why not, and how to get one. */
export function summaryHint(test: ServerTest | null, summaries: boolean): string {
  if (!test || test.status !== 'ok' || test.summary) return '';
  if (test.summary_error) return `Claude couldn’t sum it up: ${test.summary_error}`;
  return summaries
    ? 'Test it again for a one-line summary by Claude.'
    : 'For a one-line summary by Claude, turn on Use LLM analysis in Settings, then test it again.';
}
