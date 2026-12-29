import { Server, ServerState } from '../../core/server-models';
import { GridColumn, GridGrouper } from '../../shared/data-grid/grid-model';
import { ProjectNames, aboutLine, projectName, rank, testFailed, tokenText } from './server-words';
import { optionalLine, waitingCopies } from './waiting';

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
 * copy is approved), the question is optional, so it is worded gently, kept apart from the urgent ones, and gone
 * once he leaves it as it is.
 */
export function needsYou(group: ServerGroup, names: ProjectNames): Ask[] {
  const waiting = waitingCopies(group.copies);
  const bare = waiting.filter((w) => !w.runsNow).map((w) => w.project);
  const covered = waiting.filter((w) => w.runsNow && !w.left).map((w) => w.project);
  const asks: Ask[] = [];
  if (bare.length) {
    const where = bare.length === 1 ? byName(bare, names)[0] : `${bare.length} projects`;
    asks.push({ text: `Approve or reject in ${where}`, urgent: true });
  }
  if (covered.length) {
    const who = covered.length === 1 ? byName(covered, names)[0] : `${covered.length} projects`;
    asks.push({ text: optionalLine(covered.length, who), urgent: false });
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
    reviews ? `${reviews} setup ${reviews === 1 ? 'note' : 'notes'} to read` : '',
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
export function groupCost(group: ServerGroup): {
  text: string;
  failed: boolean;
  /** Null until a test measured it. */
  tokens: number | null;
} {
  // A copy that runs nowhere says nothing about sessions while another copy runs: its command differs.
  const running = group.copies.filter((c) => onCount(c) > 0);
  const counted = running.length ? running : group.copies;
  const ok = counted.find((c) => c.test?.status === 'ok');
  if (ok?.test) return { text: tokenText(ok.test.loaded), failed: false, tokens: ok.test.loaded };
  if (counted.some(testFailed)) return { text: 'Test failed', failed: true, tokens: null };
  return { text: 'Not tested yet', failed: false, tokens: null };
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

/** One row of the server table, worked out once per list rather than on every check. */
export interface ServerRow {
  readonly group: ServerGroup;
  readonly runs: string;
  /** How many projects start it, whichever copy they use. */
  readonly runCount: number;
  readonly needs: readonly Ask[];
  readonly notes: ReturnType<typeof groupNotes>;
  readonly cost: ReturnType<typeof groupCost>;
  readonly status: ServerStatus;
  /** What the server does, from the copy the row opens on; another copy may run a different program. */
  readonly about: string;
}

export function serverRow(group: ServerGroup, names: ProjectNames): ServerRow {
  return {
    group,
    runs: runsIn(group, names),
    runCount: projectsIn(group, 'on').size,
    needs: needsYou(group, names),
    notes: groupNotes(group),
    cost: groupCost(group),
    status: statusOf(group),
    about: aboutLine(group.copies[0].about),
  };
}

/** Decisions that hold a project back and problems first, then optional approvals, then review notes. */
function needsRank(r: ServerRow): number | null {
  if (r.needs.some((a) => a.urgent) || r.notes.problems) return 0;
  if (r.needs.length) return 1;
  return r.notes.reviews ? 2 : null;
}

function needsText(r: ServerRow): string {
  return [...r.needs.map((a) => a.text), r.notes.text].filter(Boolean).join('; ');
}

/** The Needs you filter's choices, by needsRank; a server that needs nothing has none. */
const NEEDS = ['Decision or problem', 'Optional choice', 'Setup note'];

/** The server table's columns. Under 720px wide, Needs you and the context fold under the name. */
export function serverColumns(): GridColumn<ServerRow>[] {
  return [
    {
      id: 'name',
      header: 'Server',
      value: (r) => r.group.name,
      filter: 'text',
      filterOn: (r) => `${r.group.name} ${r.about}`,
      size: 280,
      minSize: 140,
      hideable: false,
      groupable: false,
    },
    {
      id: 'runs',
      header: 'Runs in',
      value: (r) => r.runCount,
      text: (r) => r.runs,
      firstDir: 'desc',
      filter: 'choice',
      size: 170,
    },
    {
      id: 'needs',
      header: 'Needs you',
      value: needsRank,
      text: needsText,
      filter: 'choice',
      filterOn: (r) => NEEDS[needsRank(r) ?? -1] ?? 'Nothing',
      fold: 'wide',
      size: 240,
    },
    {
      id: 'cost',
      header: 'Context at start',
      value: (r) => r.cost.tokens,
      text: (r) => r.cost.text,
      filter: 'number',
      ranges: [
        { label: '1,000 or more', min: 1000, max: null },
        { label: '5,000 or more', min: 5000, max: null },
      ],
      align: 'end',
      firstDir: 'desc',
      fold: 'wide',
      size: 150,
    },
  ];
}

/** Orange for a decision waiting, green for running, the plain grey bar for not running. */
const STATUS_TONES: Readonly<Record<ServerStatus, string>> = {
  needs: 'orange',
  running: 'green',
  idle: '',
};

const heading = (k: string) => STATUS_HEADINGS.find((h) => h.status === k);

/** The By status view's grouping: Needs you, Running, Not running. */
export const STATUS_GROUPERS: readonly GridGrouper<ServerRow>[] = [
  {
    id: 'status',
    label: 'Status',
    key: (r) => r.status,
    order: STATUS_HEADINGS.map((h) => h.status),
    title: (k) => heading(k)?.title ?? k,
    text: (k) => heading(k)?.text ?? '',
    tone: (k) => STATUS_TONES[k as ServerStatus] ?? '',
  },
];
