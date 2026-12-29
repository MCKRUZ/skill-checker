import { Server } from '../../core/server-models';

/** A project's own copy of a server, waiting for approval in that project. */
export interface WaitingCopy {
  readonly server: Server;
  /** The project that lists it. */
  readonly project: string;
  /** The copy that runs there meanwhile; null when nothing of this server runs there until Matt decides. */
  readonly runsNow: Server | null;
  /** He chose to leave it undecided. Never true while nothing runs there: that always needs him. */
  readonly left: boolean;
}

/** Every copy of one server that waits for approval; the ones nothing covers first, then in the order given. */
export function waitingCopies(copies: readonly Server[]): WaitingCopy[] {
  return copies
    .flatMap((server) =>
      Object.entries(server.states)
        .filter(([, state]) => state === 'pending')
        .map(([project]) => {
          const runsNow = copies.find((c) => c.states[project] === 'on') ?? null;
          return { server, project, runsNow, left: server.left && !!runsNow };
        }),
    )
    .sort((a, b) => Number(!!a.runsNow) - Number(!!b.runsNow));
}

/** What starts when a server does, its command line or web address, and the names of the settings it is given. */
export function runsLine(s: Server): string {
  const runs = s.transport === 'stdio' ? [s.command, ...s.args].join(' ') : s.url;
  const settings = [...s.env_names, ...s.header_names].sort();
  return settings.length ? `${runs} with ${settings.join(', ')} set` : runs;
}

/** Whether two copies run the same thing, as far as skillcheck shows it (it never reads the settings' values). */
export function sameSetup(a: Server, b: Server): boolean {
  return a.transport === b.transport && runsLine(a) === runsLine(b);
}

/** The gentle line for project copies that wait while another copy runs. */
export function optionalLine(count: number, who: string): string {
  return count === 1
    ? `Optional: ${who} has its own version. Yours runs there until you choose.`
    : `Optional: ${who} have their own version. Yours runs there until you choose.`;
}
