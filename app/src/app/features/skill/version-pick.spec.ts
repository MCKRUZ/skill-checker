import { describe, expect, it } from 'vitest';
import { newestVersion, offeredPlan, pickVersion } from './version-pick';

const v = (...ids: string[]) => ids.map((id) => ({ id }));

describe('pickVersion', () => {
  it('should open on the newest version', () => {
    expect(pickVersion(undefined, '', v('v2', 'v1'))).toBe('v2');
  });

  it('should move to a new version when the newest was showing (an improve just finished)', () => {
    // Staying on v1 here offered to install the version the maker had just replaced.
    expect(pickVersion(v('v1'), 'v1', v('v2', 'v1'))).toBe('v2');
  });

  it('should stay on an older version the user picked', () => {
    expect(pickVersion(v('v2', 'v1'), 'v1', v('v3', 'v2', 'v1'))).toBe('v1');
  });

  it('should move to a new version made from the older one on screen', () => {
    // Improving v1 left the page on v1, so the old findings looked like the improved version's result.
    const made = { id: 'v3', parent_id: 'v1' };
    expect(pickVersion(v('v2', 'v1'), 'v1', [made, ...v('v2', 'v1')])).toBe('v3');
  });

  it('should go back to your version when you turn the new one down, and forward on reconsidering', () => {
    const offered = v('v2', 'v1');
    const turnedDown = [{ id: 'v2', turned_down_at: '2026-12-31' }, { id: 'v1' }];
    expect(newestVersion(turnedDown)?.id).toBe('v1');
    expect(pickVersion(offered, 'v2', turnedDown)).toBe('v1');
    expect(pickVersion(turnedDown, 'v1', offered)).toBe('v2');
  });

  it('should keep showing a turned-down version the user opened', () => {
    const list = [{ id: 'v2', turned_down_at: '2026-12-31' }, { id: 'v1' }];
    expect(pickVersion(list, 'v2', list)).toBe('v2');
  });

  it('should let the user go back to that older version afterwards', () => {
    const list = [{ id: 'v3', parent_id: 'v1' }, ...v('v2', 'v1')];
    expect(pickVersion(list, 'v1', list)).toBe('v1');
  });

  it('should fall back to the newest when the shown version is gone', () => {
    expect(pickVersion(v('v2', 'v1'), 'v1', v('v2'))).toBe('v2');
  });
});

describe('offeredPlan', () => {
  const plan = { version_id: 'v2' };

  it('should show an install offer only for the version on screen', () => {
    // Switching to v1 with the v2 offer open showed "Install v1" but installed v2.
    expect(offeredPlan(plan, 'v1')).toBeNull();
    expect(offeredPlan(plan, 'v2')).toBe(plan);
    expect(offeredPlan(null, 'v2')).toBeNull();
  });
});
