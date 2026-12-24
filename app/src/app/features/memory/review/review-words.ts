import {
  CheckNote,
  Choice,
  Decision,
  Piece,
  Rec,
  ReviewItem,
  ReviewResult,
  ReviewStep,
} from '../../../core/review-models';

export const REC_WORDS: Readonly<Record<Rec, string>> = {
  keep: 'Keep',
  change: 'Change',
  remove: 'Remove',
  move: 'Move',
  new: 'Add',
  review: 'Not reviewed',
};

export const CHOICE_WORDS: Readonly<Record<Choice, string>> = {
  proposal: 'Use the proposal',
  keep: 'Keep as it is',
  remove: 'Remove it',
  discuss: 'Talk it through',
};

export const STEP_WORDS: Readonly<Record<ReviewStep['step'], string>> = {
  research: 'Research current guidance on the web',
  review: 'Review every piece, with the evidence',
  check: 'Independent check by another model',
};

export type Filter = 'open' | 'all' | Rec;

export const FILTERS: readonly { readonly id: Filter; readonly label: string }[] = [
  { id: 'open', label: 'To decide' },
  { id: 'all', label: 'All' },
  { id: 'change', label: 'Change' },
  { id: 'remove', label: 'Remove' },
  { id: 'move', label: 'Move' },
  { id: 'new', label: 'Add' },
  { id: 'keep', label: 'Keep' },
];

export interface FileGroup {
  readonly file: string;
  readonly items: readonly ReviewItem[];
}

/** The file an item is about: its piece's file, or for a new piece the file it goes into. */
export function fileOf(item: ReviewItem, pieces: readonly Piece[]): string {
  return pieces.find((p) => p.id === item.piece)?.file ?? item.target;
}

/** The items under the files they're about, in the order the review read the files. */
export function groupByFile(result: ReviewResult): readonly FileGroup[] {
  const pieces = result.free.pieces;
  const order = result.free.files.filter((f) => f.under_review).map((f) => f.name);
  const files = [
    ...order,
    ...result.items.map((i) => fileOf(i, pieces)).filter((f) => !order.includes(f)),
  ];
  return [...new Set(files)]
    .map((file) => ({ file, items: result.items.filter((i) => fileOf(i, pieces) === file) }))
    .filter((g) => g.items.length);
}

/** True when the advice asks for nothing to change, so it needs no decision. */
export function settledByItself(item: ReviewItem): boolean {
  return item.rec === 'keep';
}

export function matchesFilter(
  item: ReviewItem,
  filter: Filter,
  decisions: Readonly<Record<string, Decision>>,
): boolean {
  if (filter === 'all') return true;
  if (filter === 'open') {
    const d = decisions[item.id];
    return !settledByItself(item) && (!d || d.choice === 'discuss');
  }
  return item.rec === filter;
}

/** "12 of 30 decided": the items that ask for a change, and how many of those have a decision. */
export function progressText(
  items: readonly ReviewItem[],
  decisions: Readonly<Record<string, Decision>>,
): string {
  const asks = items.filter((i) => !settledByItself(i));
  const done = asks.filter((i) => decisions[i.id] && decisions[i.id].choice !== 'discuss').length;
  return asks.length ? `${done} of ${asks.length} decided` : 'Nothing to decide';
}

/**
 * The choices a person may make about an item: a proposal only where there is one to use, and Remove only for a
 * piece that exists and isn't already what the proposal does.
 */
export function choicesFor(item: ReviewItem): readonly Choice[] {
  const proposal: Choice[] = item.rec === 'remove' || item.proposed ? ['proposal'] : [];
  const remove: Choice[] = item.piece && item.rec !== 'remove' ? ['remove'] : [];
  return [...proposal, 'keep', ...remove, 'discuss'];
}

/** What "Use the proposal" does for this item, in words. */
export function proposalWords(item: ReviewItem): string {
  if (item.rec === 'remove') return 'Remove it';
  if (item.rec === 'move') return `Move it to ${item.target}`;
  if (item.rec === 'new') return `Add it to ${item.target}`;
  return 'Use the new text';
}

export function checkWords(check: CheckNote | undefined, checked: boolean): string {
  if (!check) return checked ? '' : 'Not checked by a second model.';
  const by = check.by ?? 'The checker';
  switch (check.verdict) {
    case 'agree':
      return `${by} agreed.`;
    case 'corrected':
      return `${by} corrected this.`;
    case 'disagree':
      return `${by} disagreed.`;
    default:
      return check.note;
  }
}

export type DiffLine = { readonly kind: 'same' | 'add' | 'del'; readonly text: string };

/** Line-by-line differences from `before` to `after`, as a longest-common-lines diff. */
export function lineDiff(before: string, after: string): readonly DiffLine[] {
  const a = before.split('\n');
  const b = after.split('\n');
  if (a.length * b.length > 4_000_000) {
    return [
      ...a.map((text) => ({ kind: 'del' as const, text })),
      ...b.map((text) => ({ kind: 'add' as const, text })),
    ];
  }
  const lcs: number[][] = Array.from({ length: a.length + 1 }, () =>
    new Array<number>(b.length + 1).fill(0),
  );
  for (let i = a.length - 1; i >= 0; i--) {
    for (let j = b.length - 1; j >= 0; j--) {
      lcs[i][j] = a[i] === b[j] ? lcs[i + 1][j + 1] + 1 : Math.max(lcs[i + 1][j], lcs[i][j + 1]);
    }
  }
  const out: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      out.push({ kind: 'same', text: a[i] });
      i++;
      j++;
    } else if (lcs[i + 1][j] >= lcs[i][j + 1]) out.push({ kind: 'del', text: a[i++] });
    else out.push({ kind: 'add', text: b[j++] });
  }
  return [
    ...out,
    ...a.slice(i).map((text) => ({ kind: 'del' as const, text })),
    ...b.slice(j).map((text) => ({ kind: 'add' as const, text })),
  ];
}

/** Only the changed lines and up to `around` unchanged lines either side of them; a gap is shown as null. */
export function diffHunks(lines: readonly DiffLine[], around = 2): readonly (DiffLine | null)[] {
  const near = lines.map((_, k) =>
    lines.slice(Math.max(0, k - around), k + around + 1).some((l) => l.kind !== 'same'),
  );
  const out: (DiffLine | null)[] = [];
  lines.forEach((l, k) => {
    if (near[k]) out.push(l);
    else if (out.length && out[out.length - 1] !== null) out.push(null);
  });
  return out[out.length - 1] === null ? out.slice(0, -1) : out;
}
