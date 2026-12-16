import { describe, expect, it } from 'vitest';
import { cellText } from '../../shared/data-grid/grid-model';
import { HitRow, SearchHit, hitColumns, hitKey, withImported } from './discover-words';

export function hit(name: string, over: Partial<SearchHit> = {}): SearchHit {
  return {
    source: 'owner/repo',
    skill: name,
    name,
    installs: 0,
    url: `https://skills.sh/owner/repo/${name}`,
    ...over,
  };
}

const row = (name: string, over: Partial<HitRow> = {}): HitRow => ({
  ...hit(name),
  imported: false,
  ...over,
});

describe('discover words', () => {
  const columns = hitColumns();
  const col = (id: string) => columns.find((c) => c.id === id)!;

  it('should name the columns and keep the skill name and the import button on screen', () => {
    expect(columns.map((c) => [c.id, c.header])).toEqual([
      ['name', 'Skill'],
      ['source', 'Repository'],
      ['installs', 'Installs'],
      ['status', 'Status'],
    ]);
    expect(col('name').hideable).toBe(false);
    expect(col('status').hideable).toBe(false);
  });

  it('should put the most installed first and show installs with thousands marks', () => {
    const r = row('pdf', { installs: 12345 });
    expect(col('installs').firstDir).toBe('desc');
    expect(col('installs').align).toBe('end');
    expect(col('installs').value(r)).toBe(12345);
    expect(cellText(col('installs'), r)).toBe('12,345');
  });

  it('should fold the repository first when the table is narrow', () => {
    expect(col('source').fold).toBe('wide');
    expect(columns.filter((c) => c.fold).map((c) => c.id)).toEqual(['source']);
  });

  it('should say whether each skill is already imported, as a choice filter', () => {
    expect(col('status').filter).toBe('choice');
    expect(cellText(col('status'), row('a', { imported: true }))).toBe('Imported');
    expect(cellText(col('status'), row('b'))).toBe('Not imported');
  });

  it('should group by repository or status, not by name or install count', () => {
    expect(columns.filter((c) => c.groupable !== false).map((c) => c.id)).toEqual([
      'source',
      'status',
    ]);
  });

  it('should key a row by repository and skill, so different splits never collide', () => {
    expect(hitKey(row('c', { source: 'ab', skill: 'c' }))).not.toBe(
      hitKey(row('bc', { source: 'a', skill: 'bc' })),
    );
  });

  it('should mark a hit imported when the workspace has that repository and name', () => {
    const rows = withImported(
      [hit('pdf'), hit('commit'), hit('pdf', { source: 'other/repo' })],
      new Set(['https://github.com/owner/repo#pdf']),
    );
    expect(rows.map((r) => [r.source, r.name, r.imported])).toEqual([
      ['owner/repo', 'pdf', true],
      ['owner/repo', 'commit', false],
      ['other/repo', 'pdf', false],
    ]);
  });
});
