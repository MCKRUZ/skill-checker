import { PriceCheck, PriceDifference } from '../../core/claude-model-models';

export interface PriceLine {
  readonly tone: 'ok' | 'warn' | 'note';
  readonly text: string;
}

const FIELD_WORDS: Record<PriceDifference['field'], string> = {
  input: 'reading in',
  write_5m: 'a 5-minute cache write',
  write_1h: 'a 1-hour cache write',
  cache_read: 'a cache read',
  output: 'writing out',
};

const TABLE_WORDS: Record<PriceDifference['table'], string> = {
  app: 'skillcheck’s price list',
  relay: 'the sealed box’s relay, which enforces the spending cap',
};

/** "claude-opus-5-6" → "Opus 5.6". */
export function shortModelName(id: string): string {
  const [family = id, ...version] = id.replace(/^claude-/, '').split('-');
  const name = family.charAt(0).toUpperCase() + family.slice(1);
  return version.length ? `${name} ${version.join('.')}` : name;
}

function names(ids: readonly string[]): string {
  return ids.map(shortModelName).join(', ');
}

function differenceLine(d: PriceDifference): PriceLine {
  const band = d.band ? ` (${d.band})` : '';
  return {
    tone: 'warn',
    text:
      `${shortModelName(d.model)}${band}: ${FIELD_WORDS[d.field]} costs $${d.page} per million tokens on ` +
      `Anthropic’s page, but $${d.ours} in ${TABLE_WORDS[d.table]}.`,
  };
}

/** What a price check found, one line each, ending with when the prices were last copied by hand. */
export function priceCheckLines(c: PriceCheck): PriceLine[] {
  const lines: PriceLine[] = c.differ.map(differenceLine);
  if (c.new_on_page.length) {
    lines.push({
      tone: 'warn',
      text: `On Anthropic’s page but not in skillcheck: ${names(c.new_on_page)}. They can’t be chosen until their prices are added.`,
    });
  }
  if (c.gone_from_page.length) {
    lines.push({
      tone: 'warn',
      text: `In skillcheck but no longer on Anthropic’s page: ${names(c.gone_from_page)}.`,
    });
  }
  if (!lines.length) lines.push({ tone: 'ok', text: 'Every price matches Anthropic’s page.' });
  lines.push({
    tone: 'note',
    text: `skillcheck’s prices were last copied from the page on ${c.prices_as_of}. Nothing was changed.`,
  });
  return lines;
}
