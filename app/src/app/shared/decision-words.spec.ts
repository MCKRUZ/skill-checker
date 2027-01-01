import {
  againText,
  cannotImprove,
  cannotSwitch,
  cardMark,
  plainSummary,
  stripText,
  stripTitle,
} from './decision-words';
import { brief, improveState, kept, nothing, waiting } from './improve-state.testing';

describe('what the decision strip says', () => {
  it('should ask which version to use, and compare their verdicts', () => {
    expect(stripTitle(waiting())).toBe('v3 is ready. Keep yours or switch?');
    expect(stripText(waiting())).toBe('Yours: Review. New one: Pass. Made Dec 30, cost $0.21.');
  });

  it('should give both quality scores, since two versions often have the same verdict', () => {
    const both = {
      ...waiting(),
      yours: { ...brief(1, 'PASS'), scores: { quality: 71.6 } },
      offered: { ...brief(3, 'PASS'), scores: { quality: 84 } },
    } as ReturnType<typeof waiting>;
    expect(stripText(both)).toContain('Yours: Pass, quality 72. New one: Pass, quality 84.');
  });

  it('should not call a blocked version ready, or offer to install it', () => {
    expect(stripTitle(waiting('BLOCK'))).toBe('v3 was blocked. Keep yours?');
    expect(cannotSwitch(waiting('BLOCK'))).toContain('never installed');
    expect(cannotSwitch(waiting(''))).toContain('Check this version first');
    expect(cannotSwitch(waiting('REVIEW'))).toBe('');
  });

  it('should say what the mark means and when it was made', () => {
    expect(stripTitle(nothing())).toBe('✓ Nothing worth changing · Dec 30');
    expect(stripTitle(kept())).toBe('✓ You kept v1 · Dec 30');
    for (const marked of [nothing(), kept()])
      expect(stripText(marked)).toContain('will skip it until the skill or the checks change');
  });

  it('should say what the last answer cost before paying for it again', () => {
    expect(againText(nothing())).toContain(
      'found nothing to change. That was Dec 30. It cost $0.21.',
    );
    expect(againText(kept())).toContain(
      'You compared v3 and kept v1. That was Dec 30. Making v3 cost $0.21.',
    );
    expect(againText({ ...nothing(), cost_usd: null })).not.toContain('cost');
  });

  it('should show a summary without its Markdown marks', () => {
    expect(plainSummary('- **Trigger:** kept `/plan`\n- 3 * 4 - 2')).toBe(
      '• Trigger: kept /plan\n• 3 * 4 - 2',
    );
  });

  it('should say why the mark is gone', () => {
    const title = (why: 'skill' | 'checks' | 'installed' | '') => stripTitle(improveState({ why }));
    expect(title('')).toBe('Not improved yet');
    expect(title('skill')).toBe('Changed since the last look');
    expect(title('checks')).toBe('Checks changed since the last look');
    expect(title('installed')).toBe('New version in use');
  });

  it('should improve only a version that was checked and not blocked', () => {
    expect(cannotImprove(improveState())).toBe('');
    expect(cannotImprove(improveState({ yours: brief(1, '') }))).toContain(
      'Check this version first',
    );
    expect(cannotImprove(improveState({ yours: brief(1, 'BLOCK') }))).toContain('Blocked');
  });

  it('should mark a board card only when there is something to say', () => {
    expect(cardMark(waiting())).toBe('v3 waiting for you');
    expect(cardMark(nothing())).toBe('✓ Nothing worth changing · Dec 30');
    expect(cardMark(kept())).toBe('✓ Kept yours · Dec 30');
    expect(cardMark(improveState({ why: 'checks' }))).toBe('Checks changed since the last look');
    expect(cardMark(improveState())).toBe('');
  });
});
