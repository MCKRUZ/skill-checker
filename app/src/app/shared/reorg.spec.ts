import { ReorgChange } from '../core/models';
import { changeSummary, undoable } from './reorg';

function change(id: string, over: Partial<ReorgChange> = {}): ReorgChange {
  return {
    id,
    skill_id: 's',
    action: 'aside',
    mode: '',
    project: '',
    texts: [],
    at: '2026-12-14T15:00:00Z',
    undone_at: null,
    ...over,
  };
}

describe('reorganising a skill', () => {
  it('should offer undo only for the newest change still in effect', () => {
    const newest = change('c2', { at: '2026-12-14T16:00:00Z' });
    expect(undoable([newest, change('c1')])?.id).toBe('c2');
    expect(undoable([change('c2', { undone_at: '2026-12-14T17:00:00Z' }), change('c1')])?.id).toBe('c1');
    expect(undoable([])).toBeNull();
  });

  it('should describe a change in a few words', () => {
    expect(changeSummary(change('c1'))).toBe('Set the global copy aside');
    const moved = change('c2', { action: 'move', mode: 'link', project: 'C:\\Repos\\proj-b' });
    expect(changeSummary(moved)).toBe('Moved into proj-b by link');
    expect(changeSummary({ ...moved, undone_at: '2026-12-14T17:00:00Z' })).toBe(
      'Moved into proj-b by link (undone)',
    );
  });
});
