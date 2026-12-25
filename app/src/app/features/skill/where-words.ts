import { ProjectChoice, SkillWhere } from '../../core/models';

/** The ways a personal skill can be on; a project's own skill uses only 'everywhere' (on), 'user' and 'nowhere' (off). */
export type WhereMode = 'everywhere' | 'except' | 'only' | 'user' | 'nowhere';

/** What a skill is wherever it isn't on. */
export type Rest = 'off' | 'user';

export interface WhereChoice {
  readonly base: 'on' | 'off';
  readonly except_in: readonly string[];
  readonly rest: Rest;
}

export const RESTS: readonly { readonly rest: Rest; readonly label: string }[] = [
  { rest: 'off', label: 'Off' },
  { rest: 'user', label: 'User-only' },
];

/** What user-only means, for the skill named. */
export function userOnlyHint(name: string): string {
  return `User-only: Claude won't see it or pick it, but typing /${name} still runs it. Off: it doesn't run at all.`;
}

export const MODES: readonly { readonly mode: WhereMode; readonly label: string }[] = [
  { mode: 'everywhere', label: 'On everywhere' },
  { mode: 'except', label: 'On everywhere, except in the projects I tick' },
  { mode: 'only', label: 'On only in the projects I tick' },
  { mode: 'user', label: 'User-only everywhere' },
  { mode: 'nowhere', label: 'Off everywhere' },
];

/** Whether the mode uses the project list. */
export function picks(mode: WhereMode): boolean {
  return mode === 'except' || mode === 'only';
}

/** The mode that reads back where the skill is on now. */
export function modeOf(where: SkillWhere): WhereMode {
  if (where.base === 'on') return where.except_in.length ? 'except' : 'everywhere';
  if (where.except_in.length) return 'only';
  return where.rest === 'user' ? 'user' : 'nowhere';
}

/**
 * What the engine is asked for: on or off everywhere, the other way round in the projects ticked, and what it is
 * wherever that leaves it not on. Only the picking modes take that from `rest`; the others say it themselves.
 */
export function choiceOf(mode: WhereMode, ticked: ReadonlySet<string>, rest: Rest): WhereChoice {
  const base = mode === 'everywhere' || mode === 'except' ? 'on' : 'off';
  if (picks(mode)) return { base, except_in: [...ticked], rest };
  return { base, except_in: [], rest: mode === 'user' ? 'user' : 'off' };
}

/** Whether the choice is where the skill is on already (ticking nothing in a picking mode counts as no exceptions). */
export function sameChoice(where: SkillWhere, choice: WhereChoice): boolean {
  const now = new Set(where.except_in);
  const onEverywhere = choice.base === 'on' && !choice.except_in.length;
  return (
    where.base === choice.base &&
    (onEverywhere || where.rest === choice.rest) &&
    now.size === choice.except_in.length &&
    choice.except_in.every((p) => now.has(p))
  );
}

/** The projects whose name or folder holds the text, case ignored; all of them for no text. */
export function matching(
  projects: readonly ProjectChoice[],
  text: string,
): readonly ProjectChoice[] {
  const t = text.trim().toLowerCase();
  if (!t) return projects;
  return projects.filter(
    (p) => p.name.toLowerCase().includes(t) || (p.parent ?? '').toLowerCase().includes(t),
  );
}
