import { describe, expect, it } from 'vitest';
import {
  PermissionFile,
  PermissionFileSummary,
  PermissionList,
  RuleInfo,
} from '../../core/permission-models';
import {
  fileName,
  filterRules,
  headline,
  matchesSearch,
  modeText,
  ruleProblem,
  sections,
  stateOf,
} from './permission-words';

export function rule(over: Partial<RuleInfo> = {}): RuleInfo {
  return { rule: 'Bash(npm test)', index: 0, version: 'v0', notes: [], ...over };
}

export function summary(over: Partial<PermissionFileSummary> = {}): PermissionFileSummary {
  return {
    file: 'C:/home/.claude/settings.json',
    scope: 'user',
    project: '',
    project_name: '',
    editable: true,
    default_mode: '',
    mode_notes: [],
    directories: [],
    other: [],
    counts: { allow: 2, ask: 0, deny: 1 },
    flagged: [],
    ...over,
  };
}

/** The full file the engine sends for one summary. */
export function fileOf(s: PermissionFileSummary, rules: PermissionFile['rules']): PermissionFile {
  const { counts: _counts, flagged: _flagged, ...base } = s;
  return { ...base, rules };
}

export function permissionList(over: Partial<PermissionList> = {}): PermissionList {
  return { files: [summary()], user_file: 'C:/home/.claude/settings.json', recent: [], ...over };
}

const review = {
  level: 'review' as const,
  code: 'every_command',
  text: 'Claude may run any command.',
};
const problem = { level: 'problem' as const, code: 'skipped_glob', text: 'It does nothing.' };

describe('permission words', () => {
  it('should name each file by whose settings it is', () => {
    expect(fileName(summary())).toBe('Your settings');
    expect(fileName(summary({ scope: 'managed' }))).toBe('Your organization’s settings');
    expect(fileName(summary({ scope: 'local', project_name: 'skill-checker' }))).toBe(
      'skill-checker',
    );
  });

  it('should group files by scope, organization first, names in order', () => {
    const got = sections([
      summary({ scope: 'local', project_name: 'b', file: 'b' }),
      summary({ scope: 'project', project_name: 'z', file: 'z' }),
      summary({ scope: 'project', project_name: 'a', file: 'a' }),
      summary({ scope: 'managed', file: 'm' }),
    ]);
    expect(got.map((s) => [s.title, s.items.map((f) => f.file)])).toEqual([
      ['From your organization', ['m']],
      ['Projects, shared', ['a', 'z']],
      ['Projects, this computer', ['b']],
    ]);
  });

  it('should count every rule and what is worth a look', () => {
    const files = [
      summary({
        counts: { allow: 1000, ask: 2, deny: 5 },
        flagged: [{ ...rule(), list: 'allow', notes: [review] }],
      }),
      summary({
        scope: 'local',
        counts: { allow: 111, ask: 40, deny: 5910 },
        mode_notes: [review],
      }),
    ];
    expect(headline(files)).toBe(
      '2 settings files have rules: 1,111 allowed, 42 ask first, 5,915 never allowed. 2 things are worth a look.',
    );
    expect(headline([summary()])).toBe(
      '1 settings file has rules: 2 allowed, 0 ask first, 1 never allowed.',
    );
  });

  it('should say a rule does nothing before it says one is worth a look', () => {
    expect(stateOf(summary())).toEqual({ tone: 'quiet', text: '' });
    expect(stateOf(summary({ mode_notes: [review] })).text).toBe('1 to look at');
    const both = summary({
      flagged: [
        { ...rule(), list: 'allow', notes: [review] },
        { ...rule({ rule: '*' }), list: 'allow', notes: [problem] },
      ],
    });
    expect(stateOf(both)).toEqual({ tone: 'warn', text: '1 rule does nothing' });
  });

  it('should search names, paths, modes and the rules worth a look', () => {
    const f = summary({
      scope: 'local',
      project_name: 'skill-checker',
      default_mode: 'acceptEdits',
      flagged: [{ ...rule({ rule: 'Bash(rm -rf build)' }), list: 'allow', notes: [review] }],
    });
    for (const t of ['skill', 'ACCEPT', 'rm -rf', '.claude', ''])
      expect(matchesSearch(f, t), t).toBe(true);
    expect(matchesSearch(f, 'nothing like it')).toBe(false);
  });

  it('should filter a list and keep its order', () => {
    const rules = [
      rule({ rule: 'Read(src/**)', index: 0 }),
      rule({ rule: 'Bash(npm test)', index: 1 }),
    ];
    expect(filterRules(rules, 'npm').map((r) => r.index)).toEqual([1]);
    expect(filterRules(rules, ' ')).toBe(rules);
  });

  it('should say what a mode does', () => {
    expect(modeText('acceptEdits')).toBe('Changes files without asking');
    expect(modeText('somethingNew')).toBe('somethingNew');
    expect(modeText('')).toBe('');
  });

  it('should catch a rule that isn’t written as one before asking the engine', () => {
    for (const ok of ['Bash', 'Bash(npm run test:*)', 'mcp__github__*', 'WebFetch(domain:x.test)'])
      expect(ruleProblem(ok), ok).toBe('');
    expect(ruleProblem('  ')).toBe('Type a rule first.');
    expect(ruleProblem('two words')).toContain('Tool or Tool(…)');
  });
});
