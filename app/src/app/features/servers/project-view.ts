import { Server, ServerAction, ServerProject, ServerState } from '../../core/server-models';
import { GridColumn } from '../../shared/data-grid/grid-model';
import { Ask, ServerGroup } from './server-groups';
import { ProjectNames, projectCost, projectName, tokenText } from './server-words';
import { WaitingCopy, waitingCopies } from './waiting';

/** One server as one project sees it: the copy that loads there, and a project copy still waiting beside it. */
export interface ProjectEntry {
  readonly group: ServerGroup;
  readonly copy: Server;
  readonly state: ServerState;
  /** The project's own copy, waiting for approval while another copy runs. */
  readonly waiting: WaitingCopy | null;
}

/** A switch the project view offers, always scoped to that one project. */
export interface EntryAction {
  readonly action: ServerAction;
  readonly server: Server;
  readonly scope: string;
}

export type ProjectCost = ReturnType<typeof projectCost>;

export interface ProjectRow {
  readonly path: string;
  readonly name: string;
  /** Servers that start in a session there. */
  readonly starts: number;
  readonly asks: readonly Ask[];
  readonly cost: ProjectCost;
}

/** Which copy stands for a server in a project, best first; shadowed copies never do. */
const PICK: readonly ServerState[] = ['on', 'pending', 'off', 'rejected', 'plugin_off'];
/** Entry order: what waits on Matt, then what runs, then the rest. */
const ORDER: Readonly<Record<string, number>> = { pending: 0, on: 1 };

/** Every server that applies to the project, once each, by the copy that loads there. */
export function projectEntries(groups: readonly ServerGroup[], path: string): ProjectEntry[] {
  return groups
    .flatMap((group) => {
      const here = group.copies.filter((c) => c.states[path] && c.states[path] !== 'shadowed');
      const copy = PICK.map((s) => here.find((c) => c.states[path] === s)).find(Boolean);
      if (!copy) return [];
      const state = copy.states[path];
      const waiting =
        state === 'on' ? (waitingCopies(here).find((w) => w.project === path) ?? null) : null;
      return [{ group, copy, state, waiting }];
    })
    .sort(
      (a, b) =>
        (ORDER[a.state] ?? 2) - (ORDER[b.state] ?? 2) || a.group.name.localeCompare(b.group.name),
    );
}

/** The switches for an entry's copy in this project; a waiting copy is approved or rejected, never turned on. */
export function entryActions(
  entry: Pick<ProjectEntry, 'copy' | 'state'>,
  path: string,
): EntryAction[] {
  const at = (action: ServerAction) => ({ action, server: entry.copy, scope: path });
  switch (entry.state) {
    case 'on':
      return [at('off')];
    case 'off':
      return [at('on')];
    case 'pending':
      return [at('approve'), at('reject')];
    case 'rejected':
      return [at('approve')];
    default:
      return [];
  }
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** One row per project: what starts there, what waits on Matt, and the measured context; urgent ones first. */
export function projectRows(
  groups: readonly ServerGroup[],
  servers: readonly Server[],
  projects: readonly ServerProject[],
  names: ProjectNames,
): ProjectRow[] {
  return projects
    .map((p) => {
      const entries = projectEntries(groups, p.path);
      const bare = entries.filter((e) => e.state === 'pending').length;
      const covered = entries.filter((e) => e.waiting && !e.waiting.left).length;
      const asks: Ask[] = [
        ...(bare
          ? [
              {
                text: `${plural(bare, 'server waits', 'servers wait')} for your approval`,
                urgent: true,
              },
            ]
          : []),
        ...(covered
          ? [
              {
                text:
                  covered === 1
                    ? 'Optional: 1 server has its own version here. Yours runs until you choose.'
                    : `Optional: ${covered} servers have their own version here. Yours run until you choose.`,
                urgent: false,
              },
            ]
          : []),
      ];
      return {
        path: p.path,
        name: projectName(p.path, names),
        starts: entries.filter((e) => e.state === 'on').length,
        asks,
        cost: projectCost(servers, p.path),
      };
    })
    .sort(
      (a, b) =>
        Number(b.asks.some((x) => x.urgent)) - Number(a.asks.some((x) => x.urgent)) ||
        a.name.localeCompare(b.name) ||
        a.path.localeCompare(b.path),
    );
}

/** A project's context total, never a number standing for servers nobody measured. */
export function costText(c: ProjectCost): string {
  if (!c.measured) return c.unmeasured ? 'Not measured yet' : 'Nothing starts here';
  const all = c.measured + c.unmeasured;
  return c.unmeasured
    ? `${tokenText(c.tokens)} · ${c.measured} of ${all} measured`
    : tokenText(c.tokens);
}

/** Servers waiting on Matt first, then project copies waiting beside his own, then nothing to do. */
function asksRank(p: ProjectRow): number | null {
  if (p.asks.some((a) => a.urgent)) return 0;
  return p.asks.length ? 1 : null;
}

/** The Needs you filter's choices, by asksRank; a project with nothing waiting has none. */
const ASKS = ['Waits for your approval', 'Optional choice'];

/** The project table's columns. Under 720px wide, Needs you and the context fold under the name. */
export function projectColumns(): GridColumn<ProjectRow>[] {
  return [
    {
      id: 'name',
      header: 'Project',
      value: (p) => p.name,
      filter: 'text',
      size: 240,
      minSize: 140,
      hideable: false,
      groupable: false,
    },
    {
      id: 'starts',
      header: 'Servers that start',
      value: (p) => p.starts,
      filter: 'number',
      align: 'end',
      firstDir: 'desc',
      size: 150,
    },
    {
      id: 'needs',
      header: 'Needs you',
      value: asksRank,
      text: (p) => p.asks.map((a) => a.text).join('; '),
      filter: 'choice',
      filterOn: (p) => ASKS[asksRank(p) ?? -1] ?? 'Nothing',
      fold: 'wide',
      size: 240,
    },
    {
      id: 'cost',
      header: 'Context at start',
      value: (p) => (p.cost.measured ? p.cost.tokens : null),
      text: (p) => costText(p.cost),
      filter: 'number',
      ranges: [
        { label: '1,000 or more', min: 1000, max: null },
        { label: '5,000 or more', min: 5000, max: null },
      ],
      align: 'end',
      firstDir: 'desc',
      fold: 'wide',
      size: 200,
    },
  ];
}
