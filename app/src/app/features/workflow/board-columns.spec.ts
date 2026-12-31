import { ImproveState, SkillSummary, Stage } from '../../core/models';
import { improveState, kept, nothing, waiting } from '../../shared/improve-state.testing';
import { boardGrid, boardOf, leftAlone } from './board-columns';

const skill = (name: string, stage: Stage, improve: ImproveState) =>
  ({ id: name, name, stage, improve }) as unknown as SkillSummary;
const names = (skills: readonly SkillSummary[]) => skills.map((s) => s.name);

describe('the workflow board', () => {
  const all = [
    skill('plain', 'needs_review', improveState()),
    skill('done', 'needs_review', nothing()),
    skill('mine', 'approved', kept()),
    skill('offer', 'approved', waiting()),
    skill('rerun', 'checking', waiting()),
  ];
  const column = (id: string) => boardOf(all).find((c) => c.id === id)!;

  it('should gather waiting choices in one column, first', () => {
    expect(boardOf(all)[0].id).toBe('decide');
    expect(names(column('decide').skills)).toEqual(['offer']);
  });

  it('should leave a skill a job is working on where the work shows', () => {
    expect(names(column('working').skills)).toEqual(['rerun']);
  });

  it('should fold marked skills away in their own column', () => {
    expect(names(column('review').skills)).toEqual(['plain']);
    expect(names(column('review').quiet)).toEqual(['done']);
    expect(names(column('approved').quiet)).toEqual(['mine']);
  });

  it('should show every skill exactly once', () => {
    const shown = boardOf(all).flatMap((c) => [...c.skills, ...c.quiet]);
    expect(names(shown).sort()).toEqual(names(all).sort());
  });

  it('should have no decision column when nothing waits', () => {
    expect(boardOf(all.slice(0, 3)).map((c) => c.id)).not.toContain('decide');
  });

  it('should still fit a normal window with the seventh column', () => {
    // 1,440 pixels less the menu and margins, with five busy columns and two empty ones.
    const least = (grid: string) =>
      [...grid.matchAll(/minmax\((\d+)px/g)].reduce((sum, m) => sum + Number(m[1]) + 12, -12);
    const busy = [
      ...all,
      skill('new', 'imported', improveState()),
      skill('bad', 'blocked', improveState()),
    ];
    const quietJob = busy.filter((s) => s.stage !== 'checking');
    expect(boardOf(quietJob)).toHaveLength(7);
    expect(least(boardGrid(boardOf(quietJob)))).toBeLessThanOrEqual(1167);
  });

  it('should say what a run leaves alone', () => {
    expect(leftAlone(all)).toBe(
      '2 skipped: nothing worth changing since the last look. 1 waiting for your decision.',
    );
    expect(leftAlone(all.slice(0, 1))).toBe('');
  });
});
