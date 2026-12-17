/** How to colour a checker's own verdict word. Each checker has its own vocabulary, so green is kept for words
 * known to mean the skill passed; a word not listed here stays neutral instead of looking like a pass. */
export type VerdictTone = 'good' | 'warn' | 'bad' | 'plain';

const TONES: Readonly<Record<string, VerdictTone>> = {
  pass: 'good',
  passed: 'good',
  clean: 'good',
  safe: 'good',
  valid: 'good',
  good: 'good',
  helps: 'good',
  vendor: 'good',
  established: 'good',
  incomplete: 'warn',
  'needs work': 'warn',
  'needs tuning': 'warn',
  'no clear effect': 'warn',
  unproven: 'warn',
  caution: 'warn',
  review: 'warn',
  fail: 'bad',
  failed: 'bad',
  unsafe: 'bad',
  flagged: 'bad',
  hurts: 'bad',
  do_not_install: 'bad',
  block: 'bad',
  blocked: 'bad',
};

export function verdictTone(verdict: string): VerdictTone {
  return TONES[verdict.trim().toLowerCase()] ?? 'plain';
}
