import { SameNameCopy, SwitchChange, SwitchInfo } from '../core/models';
import { folderName } from './origin-tags';

function where(project: string): string {
  return project ? `in ${folderName(project)}` : 'everywhere';
}

type State = 'on' | 'user' | 'off';
const WORDS: Readonly<Record<State, string>> = { on: 'on', user: 'user-only', off: 'off' };

/** The state a skill's setting puts it in; "name-only" and no entry leave it on. */
function stateOf(value: unknown): State {
  return value === 'off' ? 'off' : value === 'user-invocable-only' ? 'user' : 'on';
}

const capital = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);

/** The state after "Switched": "on", "off", "to user-only". */
function toState(state: State): string {
  return state === 'user' ? `to ${WORDS.user}` : WORDS[state];
}

/** A switch change in a few words: "Switched off everywhere", "Plugin switched on in proj-a (undone)". */
export function switchSummary(c: SwitchChange): string {
  const plugin = c.section === 'enabledPlugins';
  const state = plugin ? (c.after === true ? 'on' : 'off') : stateOf(c.after);
  const what = `${plugin ? 'Plugin switched' : 'Switched'} ${toState(state)} ${where(c.project)}`;
  const by = c.source === 'seen' ? ' (outside skillcheck)' : '';
  return `${what}${by}${c.undone_at ? ' (undone)' : ''}`;
}

/** One line of a skill's switch history: every entry one choice wrote, undone together. */
export interface SwitchGroup {
  /** The newest entry's id; undoing it undoes the whole group. */
  readonly id: string;
  readonly at: string;
  readonly undone_at: string | null;
  readonly text: string;
}

/**
 * A skill's switch changes, newest first, one line per choice: "Switched off everywhere, on in proj-a, proj-b".
 * A project entry removed alongside an everywhere change just follows it, so it isn't named. Removed on its own,
 * the project goes back to how the skill was everywhere then.
 */
export function switchGroups(changes: readonly SwitchChange[]): SwitchGroup[] {
  const groups = new Map<string, SwitchChange[]>();
  for (const c of changes) {
    const key = c.batch || c.id;
    groups.set(key, [...(groups.get(key) ?? []), c]);
  }
  return [...groups.values()].map((rows) => ({
    id: rows[0].id,
    at: rows[0].at,
    undone_at: rows[0].undone_at,
    text: groupText(rows, changes),
  }));
}

/**
 * The state a change left its place in. A removed project entry leaves the project with the last change made
 * everywhere before it; with none in the history, with the other of on and off.
 */
function stateAfter(c: SwitchChange, changes: readonly SwitchChange[]): State {
  if (c.after !== null || !c.project) return stateOf(c.after);
  const wider = changes
    .slice(changes.indexOf(c) + 1)
    .find((x) => !x.project && x.section === c.section);
  if (wider) {
    const undoneByThen = !!wider.undone_at && wider.undone_at <= c.at;
    return stateOf(undoneByThen ? wider.before : wider.after);
  }
  return stateOf(c.before) === 'on' ? 'off' : 'on';
}

function groupText(rows: readonly SwitchChange[], changes: readonly SwitchChange[]): string {
  const everywhere = rows.find((c) => !c.project);
  const local = rows.filter((c) => c.project && (c.after !== null || !everywhere));
  const names = (state: State) =>
    local.filter((c) => stateAfter(c, changes) === state).map((c) => folderName(c.project));
  const parts = [
    ...(everywhere ? [[stateOf(everywhere.after), 'everywhere'] as const] : []),
    ...(['on', 'user', 'off'] as const)
      .map((state) => [state, names(state)] as const)
      .filter(([, n]) => n.length)
      .map(([state, n]) => [state, `in ${n.join(', ')}`] as const),
  ].map(([state, at], i) => `${i ? WORDS[state] : toState(state)} ${at}`);
  const by = rows[0].source === 'seen' ? ' (outside skillcheck)' : '';
  return `Switched ${parts.join(', ')}${by}${rows[0].undone_at ? ' (undone)' : ''}`;
}

/** The projects that differ from everywhere, by state: "off in a, b, user-only in c"; '' for none. */
function differs(info: SwitchInfo): string {
  return [
    info.off_in.length ? `off in ${info.off_in.join(', ')}` : '',
    info.user_in.length ? `user-only in ${info.user_in.join(', ')}` : '',
  ]
    .filter(Boolean)
    .join(', ');
}

/** Where a skill is off or user-only, in words, or '' when it is on wherever it applies. */
export function switchLine(info: SwitchInfo | null | undefined, project = ''): string {
  if (!info || info.state === 'on') return '';
  if (info.state === 'some') return capital(differs(info));
  const word = capital(WORDS[info.state]);
  if (project) return `${word} in ${folderName(project)}`;
  const on = info.on_in.length ? ` except ${info.on_in.join(', ')}` : '';
  return [`${word} everywhere${on}`, differs(info)].filter(Boolean).join(', ');
}

/** A short tag for the board: "Off", "User-only", "Off in 2 projects", or '' when it is on. */
export function switchTag(info: SwitchInfo | null | undefined): string {
  if (!info || info.state === 'on') return '';
  if (info.state !== 'some') return capital(WORDS[info.state]);
  const places = [...info.off_in, ...info.user_in];
  const word = !info.user_in.length ? 'Off' : !info.off_in.length ? 'User-only' : 'Not on';
  return places.length === 1 ? `${word} in ${places[0]}` : `${word} in ${places.length} projects`;
}

/** What Claude Code does with another copy of the same name, in one sentence. */
export function roleLine(c: SameNameCopy): string {
  const project = folderName(String(c.origin['project'] ?? ''));
  switch (c.role) {
    case 'plugin':
      return `Runs as /${String(c.origin['plugin'] ?? '').split('@')[0]}:${c.name}, beside the others.`;
    case 'claude_ai':
      return 'Synced from your Claude.ai account.';
    case 'global':
      return "The global copy: wherever it is on, it runs instead of a project's own copy.";
    case 'aside':
      return "The global copy, set aside: Claude Code doesn't load it, so the projects' own copies run.";
    case 'project':
      return `Runs in ${project}.`;
    case 'project_shadowed':
      return `Doesn't run in ${project}: the global copy runs there instead.`;
    case 'off':
      return `Off in ${project}: the switch goes by name, so it covers this copy too.`;
  }
}
