import { describe, expect, it } from 'vitest';
import { ReviewItem, ReviewResult } from '../../../core/review-models';
import {
  choicesFor,
  diffHunks,
  groupByFile,
  lineDiff,
  matchesFilter,
  progressText,
} from './review-words';

export function item(over: Partial<ReviewItem> = {}): ReviewItem {
  return {
    id: '0.1',
    piece: '0.1',
    rec: 'change',
    title: 'Testing',
    purpose: 'How to run tests.',
    why: 'Tests were run with the wrong launcher.',
    advice: 'Say python -m pytest once.',
    confidence: 'High',
    evidence: [{ source: 'files/CLAUDE.md', quote: 'python -m pytest', found: true }],
    proposed: '## Testing\n\nRun python -m pytest.\n',
    target: '',
    after: '',
    ...over,
  };
}

export function result(items: readonly ReviewItem[]): ReviewResult {
  const piece = (id: string, file: string, heading: string, text: string) => ({
    id,
    file,
    heading,
    start: 1,
    end: 2,
    text,
    tokens: 10,
    hash: id,
  });
  return {
    summary: 'Mostly good.',
    items,
    free: {
      files: [
        {
          name: 'CLAUDE.md',
          path: 'C:\\u\\.claude\\CLAUDE.md',
          loads: 'every session',
          under_review: true,
          tokens: 20,
          lines: 4,
        },
        {
          name: 'rules/style.md',
          path: 'C:\\u\\.claude\\rules\\style.md',
          loads: 'every session',
          under_review: true,
          tokens: 10,
          lines: 2,
        },
      ],
      pieces: [
        piece('0.0', 'CLAUDE.md', '# Global', '# Global\n\nIntro.\n'),
        piece('0.1', 'CLAUDE.md', '## Testing', '## Testing\n\nRun tests.\n'),
        piece('1.0', 'rules/style.md', '## Style', '## Style\n\nShort lines.\n'),
      ],
      repeats: [],
      every_session_tokens: 30,
    },
    checked: true,
    check_note: 'Checked by Fable 5.2',
  };
}

describe('review words', () => {
  it('should group items under their file in reading order, a new piece under the file it goes into', () => {
    const r = result([
      item({ id: 'n1', piece: '', rec: 'new', target: 'rules/style.md' }),
      item({ id: '0.0', piece: '0.0', rec: 'keep' }),
      item({ id: '1.0', piece: '1.0' }),
    ]);
    expect(groupByFile(r).map((g) => [g.file, g.items.map((i) => i.id)])).toEqual([
      ['CLAUDE.md', ['0.0']],
      ['rules/style.md', ['n1', '1.0']],
    ]);
  });

  it('should count only advice that asks for a change, and a talk-it-through as undecided', () => {
    const items = [
      item({ id: 'a' }),
      item({ id: 'b', rec: 'remove' }),
      item({ id: 'c', rec: 'keep' }),
    ];
    const d = (choice: 'proposal' | 'discuss') => ({
      item: '',
      choice,
      note: '',
      piece_hash: '',
      at: '',
    });
    expect(progressText(items, { a: d('proposal'), b: d('discuss') })).toBe('1 of 2 decided');
    expect(matchesFilter(items[1], 'open', { b: d('discuss') })).toBe(true);
    expect(matchesFilter(items[0], 'open', { a: d('proposal') })).toBe(false);
    expect(matchesFilter(items[2], 'open', {})).toBe(false);
    expect(progressText([items[2]], {})).toBe('Nothing to decide');
  });

  it('should offer a proposal only where there is one, and Remove only for a piece that exists', () => {
    expect(choicesFor(item())).toEqual(['proposal', 'keep', 'remove', 'discuss']);
    expect(choicesFor(item({ rec: 'keep', proposed: '' }))).toEqual(['keep', 'remove', 'discuss']);
    expect(choicesFor(item({ rec: 'remove', proposed: '' }))).toEqual(['proposal', 'keep', 'discuss']);
    expect(choicesFor(item({ rec: 'new', piece: '', target: 'x.md' }))).toEqual([
      'proposal',
      'keep',
      'discuss',
    ]);
  });

  it('should show what changed line by line, with a little unchanged text around it', () => {
    const before = ['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h'].join('\n');
    const after = ['a', 'b', 'c', 'D', 'e', 'f', 'g', 'h', 'i'].join('\n');
    const diff = lineDiff(before, after);
    expect(diff.filter((l) => l.kind !== 'same')).toEqual([
      { kind: 'del', text: 'd' },
      { kind: 'add', text: 'D' },
      { kind: 'add', text: 'i' },
    ]);
    expect(diffHunks(diff, 1).map((l) => (l ? l.kind[0] + l.text : '…'))).toEqual([
      'sc',
      'dd',
      'aD',
      'se',
      '…',
      'sh',
      'ai',
    ]);
  });
});
