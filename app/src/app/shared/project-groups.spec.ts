import { describe, expect, it } from 'vitest';
import { ProjectChoice } from '../core/models';
import { OTHER_FOLDERS, projectGroups } from './project-groups';

const p = (name: string, group?: 'project' | 'other'): ProjectChoice => ({ path: `C:\\${name}`, name, group });

describe('projectGroups', () => {
  it('should put the projects first and the other folders after, in the order given', () => {
    const groups = projectGroups([p('a'), p('Downloads', 'other'), p('b', 'project'), p('D:\\', 'other')]);
    expect(groups.map((g) => [g.label, g.items.map((i) => i.name)])).toEqual([
      ['Projects', ['a', 'b']],
      [OTHER_FOLDERS, ['Downloads', 'D:\\']],
    ]);
  });

  it('should leave out a group with nothing in it', () => {
    expect(projectGroups([p('a')]).map((g) => g.label)).toEqual(['Projects']);
    expect(projectGroups([])).toEqual([]);
  });
});
