import { GridColumn } from '../../shared/data-grid/grid-model';

/** One skill skills.sh found for a search. */
export interface SearchHit {
  readonly source: string;
  readonly skill: string;
  readonly name: string;
  readonly installs: number;
  readonly url: string;
}

/** A search hit, and whether the workspace already has it. */
export interface HitRow extends SearchHit {
  readonly imported: boolean;
}

export const hitKey = (h: SearchHit): string => `${h.source}#${h.skill}`;

/** Each hit marked imported when `imported` holds its GitHub address and name, as "url#name". */
export function withImported(hits: readonly SearchHit[], imported: ReadonlySet<string>): HitRow[] {
  return hits.map((h) => ({
    ...h,
    imported: imported.has(`https://github.com/${h.source}#${h.name}`),
  }));
}

/** The results table's columns. Installs puts the most installed first. */
export function hitColumns(): GridColumn<HitRow>[] {
  return [
    {
      id: 'name',
      header: 'Skill',
      value: (h) => h.name,
      filter: 'text',
      minSize: 140,
      hideable: false,
      groupable: false,
    },
    {
      id: 'source',
      header: 'Repository',
      value: (h) => h.source,
      filter: 'choice',
      fold: 'wide',
      size: 200,
    },
    {
      id: 'installs',
      header: 'Installs',
      value: (h) => h.installs,
      text: (h) => h.installs.toLocaleString('en-US'),
      filter: 'number',
      ranges: [
        { label: '100 or more', min: 100, max: null },
        { label: '1,000 or more', min: 1000, max: null },
        { label: '10,000 or more', min: 10_000, max: null },
      ],
      align: 'end',
      firstDir: 'desc',
      size: 100,
      groupable: false,
    },
    {
      id: 'status',
      header: 'Status',
      value: (h) => (h.imported ? 'Imported' : 'Not imported'),
      align: 'end',
      filter: 'choice',
      hideable: false,
      size: 120,
    },
  ];
}
