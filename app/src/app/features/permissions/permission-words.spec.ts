import { describe, expect, it } from 'vitest';
import {
  PermissionFile,
  PermissionFileSummary,
  PermissionList,
  RuleInfo,
} from '../../core/permission-models';
import { cellText, displayed } from '../../shared/data-grid/grid-model';
import {
  PERMISSION_GROUPERS,
  PERMISSION_SORT,
  fileName,
  filterRules,
  headline,
  inNameOrder,
  matchesSearch,
  modeText,
  permissionColumns,
  ruleProblem,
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
    const files = [
      summary({ scope: 'local', project_name: 'b', file: 'b' }),
      summary({ scope: 'project', project_name: 'z', file: 'z' }),
      summary({ scope: 'project', project_name: 'a', file: 'a' }),
      summary({ scope: 'managed', file: 'm' }),
    ];
    const got = displayed(inNameOrder(files), PERMISSION_GROUPERS, new Set(), (f) => f.file);
    expect(got.map((i) => (i.kind === 'group' ? `${i.title} ${i.count}` : i.row.file))).toEqual([
      'From your organization 1',
      'm',
      'Projects, shared 2',
      'a',
      'z',
      'Projects, this computer 1',
      'b',
    ]);
  });

  it('should colour each band and say what it holds', () => {
    const [scope] = PERMISSION_GROUPERS;
    expect(PERMISSION_GROUPERS.length).toBe(1);
    expect(['managed', 'user', 'project', 'local'].map((k) => scope.tone!(k))).toEqual([
      'orange',
      'blue',
      'green',
      'violet',
    ]);
    expect(scope.text!('local')).toBe(
      'In a project’s settings.local.json, kept on this computer only.',
    );
  });

  it('should list the rows by the name they show, A to Z, and open sorted by name', () => {
    const rows = inNameOrder([
      summary({ scope: 'project', project_name: 'beta', file: 'b2' }),
      summary({ scope: 'local', project_name: 'beta', file: 'b1' }),
      summary({ scope: 'project', project_name: 'alpha', file: 'a' }),
      summary({ file: 'y' }),
    ]);
    expect(rows.map((f) => f.file)).toEqual(['a', 'b1', 'b2', 'y']);
    expect(PERMISSION_SORT).toEqual({ id: 'name', desc: false });
  });

  it('should show whose file it is and its counts, biggest first', () => {
    const cols = permissionColumns();
    expect(
      cols.map((c) => [c.id, c.header, c.fold ?? '', c.filter ?? 'text', c.firstDir ?? 'asc']),
    ).toEqual([
      ['name', 'Settings file', '', 'text', 'asc'],
      ['whose', 'Whose', 'wide', 'choice', 'asc'],
      ['allow', 'Allowed', 'wide', 'text', 'desc'],
      ['ask', 'Asks', 'wide', 'text', 'desc'],
      ['deny', 'Never', 'wide', 'text', 'desc'],
    ]);
    expect(cols[0].hideable).toBe(false);
    expect(cols[0].groupable).toBe(false);
    const f = summary({
      scope: 'local',
      project_name: 'billing',
      counts: { allow: 1000, ask: 0, deny: 7 },
    });
    expect(cols.map((c) => cellText(c, f))).toEqual([
      'billing',
      'Projects, this computer',
      '1,000',
      '0',
      '7',
    ]);
    expect(cols.slice(2).map((c) => c.value(f))).toEqual([1000, 0, 7]);
    const whose = cols[1];
    expect(
      ['managed', 'user', 'project', 'local'].map((k) =>
        whose.value(summary({ scope: k as 'user' })),
      ),
    ).toEqual([0, 1, 2, 3]);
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
