import { InventorySkill, MadeKind } from '../../core/skill-inventory-models';
import { GridColumn } from '../../shared/data-grid/grid-model';

export const MADE_WORDS: Readonly<Record<MadeKind, string>> = {
  made: 'Made by you',
  downloaded: 'Downloaded',
  probably: 'Probably downloaded',
  unchecked: 'Not checked yet',
  unknown: 'Can’t tell',
};

const MADE_RANK: Readonly<Record<MadeKind, number>> = {
  made: 0,
  downloaded: 1,
  probably: 2,
  unchecked: 3,
  unknown: 4,
};

/** "Made by you", "Downloaded", …: who made the skill, as the table shows it. */
export function madeWord(s: InventorySkill): string {
  return MADE_WORDS[s.made.kind];
}

/** The second line under the word: where it came from, or that you set the label yourself. */
export function madeSource(s: InventorySkill): string {
  if (s.made.by_hand && !s.made.source) return 'Set by you';
  return s.made.source;
}

/** How many skills are in each "made by" answer. */
export function madeTotals(skills: readonly InventorySkill[]): Readonly<Record<MadeKind, number>> {
  const count = (kind: MadeKind) => skills.filter((s) => s.made.kind === kind).length;
  return {
    made: count('made'),
    downloaded: count('downloaded'),
    probably: count('probably'),
    unchecked: count('unchecked'),
    unknown: count('unknown'),
  };
}

/** The "Made by" column. It filters and groups by the word alone, so all downloads share one choice. */
export function madeColumn(): GridColumn<InventorySkill> {
  return {
    id: 'made',
    header: 'Made by',
    value: (s) => MADE_RANK[s.made.kind],
    text: madeWord,
    filter: 'choice',
    fold: 'wide',
    size: 190,
  };
}
