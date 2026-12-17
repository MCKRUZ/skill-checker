import { originTags } from './origin-tags';

describe('originTags', () => {
  it('should say a skill in the personal folder applies everywhere, and how it got there', () => {
    expect(originTags({ applies: 'global', via: 'own' })).toEqual({
      where: 'Global',
      whereKey: 'global',
      from: 'Your skills folder',
      fromKind: 'own',
    });
    expect(originTags({ applies: 'global', via: 'pack', repo: 'mattpocock/skills' }).from).toBe(
      'Skill pack: mattpocock/skills',
    );
    expect(originTags({ applies: 'global', via: 'claude_ai' }).from).toBe('Claude.ai account');
    expect(
      originTags({
        applies: 'global',
        via: 'project_link',
        linked_from: 'C:\\Repos\\pluralsight-skill',
      }).from,
    ).toBe('Linked from pluralsight-skill');
  });

  it('should name the plugin without its marketplace', () => {
    expect(
      originTags({ applies: 'global', via: 'plugin', plugin: 'deep-plan@piercelamb-plugins' }),
    ).toEqual({
      where: 'Global',
      whereKey: 'global',
      from: 'Plugin: deep-plan',
      fromKind: 'plugin',
    });
  });

  it('should name the project a project skill belongs to', () => {
    const tags = originTags({ applies: 'project', project: 'C:\\Repos\\RotasAI', via: 'project' });
    expect(tags.where).toBe('Project: RotasAI');
    expect(tags.whereKey).toBe('project:C:\\Repos\\RotasAI');
    expect(tags.fromKind).toBe('project');
  });

  it('should label a global copy set aside, which Claude Code no longer loads', () => {
    const t = originTags({ type: 'claude-code', applies: 'aside', via: 'own' });
    expect([t.where, t.whereKey, t.fromKind]).toEqual(['Set aside', 'aside', 'own']);
  });

  it('should give no "where" label to skills Claude Code does not load', () => {
    expect(originTags({ type: 'github', owner: 'anthropics', repo: 'skills' })).toEqual({
      where: null,
      whereKey: 'none',
      from: 'GitHub: anthropics/skills',
      fromKind: 'github',
    });
    expect(originTags({ type: 'local', path: 'C:\\x\\tidy' }).fromKind).toBe('folder');
    expect(originTags({ type: 'made', maker: 'claude' }).fromKind).toBe('made');
  });
});
