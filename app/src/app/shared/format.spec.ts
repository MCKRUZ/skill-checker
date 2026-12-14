import { dollars, originLabel, relativeTime } from './format';

describe('relativeTime', () => {
  const now = Date.parse('2026-12-14T06:00:00Z');

  it('should say how long ago, in the largest whole unit', () => {
    expect(relativeTime('2026-12-14T05:59:50Z', now)).toBe('just now');
    expect(relativeTime('2026-12-14T05:50:00Z', now)).toBe('10 min ago');
    expect(relativeTime('2026-12-14T03:00:00Z', now)).toBe('3 h ago');
    expect(relativeTime('2026-12-13T06:00:00Z', now)).toBe('yesterday');
    expect(relativeTime('2026-12-10T06:00:00Z', now)).toBe('4 days ago');
  });

  it('should show nothing for a missing or unreadable time', () => {
    expect(relativeTime(null, now)).toBe('');
    expect(relativeTime('not a date', now)).toBe('');
  });
});

describe('dollars', () => {
  it('should keep a third decimal for amounts under ten cents', () => {
    expect(dollars(0.004)).toBe('$0.004');
    expect(dollars(1.5)).toBe('$1.50');
    expect(dollars(null)).toBe('');
  });
});

describe('originLabel', () => {
  it('should name a GitHub skill by repo and path', () => {
    expect(
      originLabel({ type: 'github', owner: 'anthropics', repo: 'skills', rel: 'skills/pdf' }),
    ).toBe('anthropics/skills/skills/pdf');
    expect(originLabel({ type: 'github', owner: 'a', repo: 'b', rel: '.' })).toBe('a/b');
  });

  it('should shorten a local path to its last two folders', () => {
    expect(originLabel({ type: 'folder', path: 'C:\\Users\\me\\skills\\commit-helper' })).toBe(
      '…/skills/commit-helper',
    );
  });

  it('should say which maker wrote a new skill', () => {
    expect(originLabel({ type: 'made', maker: 'claude' })).toBe('Written by claude');
  });
});
