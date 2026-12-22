import { SameNameCopy, SwitchChange } from '../core/models';
import { roleLine, switchGroups, switchLine, switchSummary, switchTag } from './switches';

function change(over: Partial<SwitchChange> = {}): SwitchChange {
  return {
    id: 'sw1',
    section: 'skillOverrides',
    name: 'tdd',
    file: 'C:\\Users\\me\\.claude\\settings.json',
    project: '',
    before: null,
    after: 'off',
    source: 'skillcheck',
    texts: [],
    at: '2026-12-14T15:00:00Z',
    undone_at: null,
    ...over,
  };
}

describe('switch words', () => {
  it('should say what a skill or plugin switch did, and where', () => {
    expect(switchSummary(change())).toBe('Switched off everywhere');
    expect(switchSummary(change({ after: null, project: 'C:\\Repos\\proj-a' }))).toBe(
      'Switched on in proj-a',
    );
    const plugin = change({ section: 'enabledPlugins', before: true, after: false });
    expect(switchSummary({ ...plugin, undone_at: '2026-12-14T16:00:00Z' })).toBe(
      'Plugin switched off everywhere (undone)',
    );
    expect(switchSummary(change({ source: 'seen' }))).toBe(
      'Switched off everywhere (outside skillcheck)',
    );
  });

  it('should show one line per choice, naming where it went on and off', () => {
    const at = '2026-12-22T10:00:00Z';
    const batch = [
      change({ id: 'b3', batch: 'swb1', at, project: 'C:\\R\\proj-b', before: null, after: 'on' }),
      change({ id: 'b2', batch: 'swb1', at, project: 'C:\\R\\proj-a', before: null, after: 'on' }),
      change({ id: 'b1', batch: 'swb1', at, project: 'C:\\R\\proj-c', before: 'on', after: null }),
      change({ id: 'b0', batch: 'swb1', at }),
    ];
    const groups = switchGroups([...batch, change({ id: 'old', at: '2026-12-01T10:00:00Z' })]);
    expect(groups.map((g) => [g.id, g.text])).toEqual([
      ['b3', 'Switched off everywhere, on in proj-b, proj-a'],
      ['old', 'Switched off everywhere'],
    ]);
  });

  it('should say a project entry removed on its own flipped that project', () => {
    const removed = change({ project: 'C:\\R\\proj-a', before: 'on', after: null });
    expect(switchGroups([removed])[0].text).toBe('Switched off in proj-a');
    const back = change({ project: 'C:\\R\\proj-a', before: 'off', after: null, undone_at: 'x' });
    expect(switchGroups([back])[0].text).toBe('Switched on in proj-a (undone)');
  });

  it('should name the projects where a skill is still on or already off', () => {
    expect(switchLine({ state: 'on', off_in: [], on_in: [] })).toBe('');
    expect(switchLine({ state: 'off', off_in: [], on_in: ['proj-a'] })).toBe(
      'Off everywhere except proj-a',
    );
    expect(switchLine({ state: 'some', off_in: ['a', 'b'], on_in: [] })).toBe('Off in a, b');
    expect(switchLine({ state: 'off', off_in: ['proj-a'], on_in: [] }, 'C:\\R\\proj-a')).toBe(
      'Off in proj-a',
    );
    expect(switchTag({ state: 'some', off_in: ['a', 'b'], on_in: [] })).toBe('Off in 2 projects');
    expect(switchTag({ state: 'some', off_in: ['a'], on_in: [] })).toBe('Off in a');
    expect(switchTag(null)).toBe('');
  });

  it("should say which copy of a name Claude Code runs", () => {
    const copy = (role: SameNameCopy['role']): SameNameCopy => ({
      id: 'x',
      name: 'tdd',
      origin: { project: 'C:\\Repos\\proj-a', plugin: 'mattpocock-skills@market' },
      role,
      switch: null,
    });
    expect(roleLine(copy('plugin'))).toBe('Runs as /mattpocock-skills:tdd, beside the others.');
    expect(roleLine(copy('project_shadowed'))).toBe(
      "Doesn't run in proj-a: the global copy runs there instead.",
    );
    expect(roleLine(copy('off'))).toContain('goes by name');
  });
});
