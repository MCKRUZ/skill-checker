import { describe, expect, it } from 'vitest';
import { PriceCheck } from '../../core/claude-model-models';
import { priceCheckLines, shortModelName } from './price-check-words';

const CLEAN: PriceCheck = {
  differ: [],
  new_on_page: [],
  gone_from_page: [],
  prices_as_of: '2026-12-16',
  page: 'https://platform.claude.com/docs/en/about-claude/pricing.md',
};

describe('shortModelName', () => {
  it('should turn a model id into the name people use', () => {
    expect(shortModelName('claude-opus-5-6')).toBe('Opus 5.6');
    expect(shortModelName('claude-haiku-4-5')).toBe('Haiku 4.5');
    expect(shortModelName('claude-opus-4')).toBe('Opus 4');
  });
});

describe('priceCheckLines', () => {
  it('should say everything matches only when nothing differs, is new or is gone', () => {
    const lines = priceCheckLines(CLEAN);
    expect(lines[0]).toEqual({ tone: 'ok', text: 'Every price matches Anthropic’s page.' });
    expect(lines.at(-1)?.text).toContain('2026-12-16');
    expect(lines.at(-1)?.text).toContain('Nothing was changed');
  });

  it('should name each differing rate, which list has it, and both values', () => {
    const lines = priceCheckLines({
      ...CLEAN,
      differ: [
        {
          table: 'relay',
          model: 'claude-fable-5-2',
          band: '',
          field: 'output',
          ours: 40,
          page: 45,
        },
        {
          table: 'app',
          model: 'claude-haiku-5-5',
          band: 'long prompts',
          field: 'input',
          ours: 0.5,
          page: 0.6,
        },
      ],
    });
    const texts = lines.map((l) => l.text);
    expect(
      texts.some((t) => t.includes('Fable 5.2') && t.includes('$45') && t.includes('$40')),
    ).toBe(true);
    expect(texts.some((t) => t.includes('relay'))).toBe(true);
    expect(texts.some((t) => t.includes('Haiku 5.5') && t.includes('long prompts'))).toBe(true);
    expect(lines.some((l) => l.tone === 'ok')).toBe(false);
  });

  it('should list models the page has and skillcheck lacks, and say they cannot be chosen yet', () => {
    const lines = priceCheckLines({
      ...CLEAN,
      new_on_page: ['claude-opus-5-6', 'claude-sonnet-5-6'],
    });
    const line = lines.find((l) => l.text.includes('Opus 5.6'));
    expect(line?.text).toContain('Sonnet 5.6');
    expect(line?.text).toContain('can’t be chosen');
    expect(lines.some((l) => l.tone === 'ok')).toBe(false);
  });

  it('should list models skillcheck prices that the page no longer has', () => {
    const lines = priceCheckLines({ ...CLEAN, gone_from_page: ['claude-haiku-4-5'] });
    expect(lines.some((l) => l.text.includes('Haiku 4.5') && l.text.includes('no longer'))).toBe(
      true,
    );
  });
});
