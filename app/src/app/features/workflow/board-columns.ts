import { SkillSummary, Stage } from '../../core/models';
import { isMarked } from '../../shared/decision-words';

interface Column {
  readonly id: string;
  readonly title: string;
  readonly hint: string;
  readonly stages: readonly Stage[];
}

export interface BoardColumn extends Column {
  readonly skills: readonly SkillSummary[];
  /** The ones with nothing worth changing, folded away under the rest. */
  readonly quiet: readonly SkillSummary[];
}

/** A new version waits for a choice. It is on the board only when there is one. */
const DECIDE: Column = {
  id: 'decide',
  title: 'Your decision',
  hint: 'A new version is ready to compare',
  stages: [],
};

/** Left to right is the workflow: find & import → check → improve → approve → install. */
const COLUMNS: readonly Column[] = [
  { id: 'imported', title: 'Imported', hint: 'Waiting for a first check', stages: ['imported'] },
  {
    id: 'working',
    title: 'Checking & improving',
    hint: 'Checkers or a maker are working on these',
    stages: ['checking', 'improving'],
  },
  {
    id: 'review',
    title: 'Needs review',
    hint: 'Issues found, or too few checkers ran',
    stages: ['needs_review'],
  },
  { id: 'approved', title: 'Approved', hint: 'Passed; ready to install', stages: ['approved'] },
  {
    id: 'installed',
    title: 'Installed',
    hint: 'Copied into your skills folder',
    stages: ['installed'],
  },
  {
    id: 'blocked',
    title: 'Blocked',
    hint: 'Confirmed security problems; never installed',
    stages: ['blocked'],
  },
];

const WORKING: readonly Stage[] = ['checking', 'improving'];

/** Whether the skill waits for its owner to choose a version, and no job is working on it. */
export function needsDecision(s: SkillSummary): boolean {
  return s.improve.state === 'waiting' && !WORKING.includes(s.stage);
}

export function boardOf(skills: readonly SkillSummary[]): readonly BoardColumn[] {
  const decide = skills.filter(needsDecision);
  const rest = COLUMNS.map((c) => {
    const here = skills.filter((s) => c.stages.includes(s.stage) && !needsDecision(s));
    return {
      ...c,
      skills: here.filter((s) => !isMarked(s.improve)),
      quiet: here.filter((s) => isMarked(s.improve)),
    };
  });
  return decide.length ? [{ ...DECIDE, skills: decide, quiet: [] }, ...rest] : rest;
}

/** What a workflow run over these skills leaves alone, or ''. */
export function leftAlone(skills: readonly SkillSummary[]): string {
  const marked = skills.filter((s) => isMarked(s.improve)).length;
  const waiting = skills.filter(needsDecision).length;
  return [
    marked && `${marked} skipped: nothing worth changing since the last look.`,
    waiting && `${waiting} waiting for your decision.`,
  ]
    .filter(Boolean)
    .join(' ');
}

/** Column widths. The seventh column, for your decisions, takes its room from the others' least widths. */
export function boardGrid(columns: readonly BoardColumn[]): string {
  const [busy, empty] = columns.some((c) => c.id === DECIDE.id) ? [184, 84] : [210, 128];
  return columns
    .map((c) =>
      c.skills.length + c.quiet.length ? `minmax(${busy}px, 1fr)` : `minmax(${empty}px, 0.55fr)`,
    )
    .join(' ');
}
