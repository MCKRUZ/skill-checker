/** The models Claude actions may use, and each action's choices (engine: skillcheck/claude_models.py). */

export interface ClaudeModel {
  readonly id: string;
  readonly label: string;
  /** Dollars per million tokens; null when the price isn't known. */
  readonly input_usd: number | null;
  readonly output_usd: number | null;
}

export interface ClaudeFeature {
  readonly key: string;
  readonly label: string;
  /** "click": a button you press; "auto": something that runs on its own. */
  readonly starts: 'click' | 'auto';
  readonly default: string;
  /** The setting that holds this action's model. */
  readonly setting: string;
  /** The models it may use, in order; "" is Claude Code's own default. */
  readonly allowed: readonly string[];
  /** The models it can't use, and why. */
  readonly never: readonly string[];
  readonly never_why: string;
  /** The model it uses now. */
  readonly current: string;
}

export interface ClaudeModels {
  readonly models: readonly ClaudeModel[];
  readonly features: readonly ClaudeFeature[];
}

/** The model whose measured costs the engine quotes (claude_models.OPUS). */
export const OPUS = 'claude-opus-5-5';

export const CLI_DEFAULT_LABEL = 'Claude Code’s default';

/** The name to show for a model id; "" is Claude Code's own default. */
export function modelLabel(models: readonly ClaudeModel[], id: string): string {
  if (!id) return CLI_DEFAULT_LABEL;
  return models.find((m) => m.id === id)?.label ?? id;
}

/**
 * Dollars at API prices for a prompt of `inChars` characters and an answer of `outTokens` tokens, as the engine
 * reckons it (four characters to a token); null when the model's price isn't known.
 */
export function estimateUsd(
  model: ClaudeModel | undefined,
  inChars: number,
  outTokens: number,
): number | null {
  if (!model || model.input_usd === null || model.output_usd === null) return null;
  return ((inChars / 4) * model.input_usd + outTokens * model.output_usd) / 1_000_000;
}

/** "about $0.12", or "under $0.01"; empty when there is no estimate. */
export function costWords(usd: number | null | undefined): string {
  if (usd === null || usd === undefined) return '';
  return usd < 0.01 ? 'under $0.01' : `about $${usd.toFixed(2)}`;
}

export interface FeatureGroup {
  readonly title: string;
  readonly note: string;
  readonly features: readonly ClaudeFeature[];
}

/** The actions in two groups for Settings: the buttons you press, then what runs on its own. */
export function featureGroups(features: readonly ClaudeFeature[]): readonly FeatureGroup[] {
  return [
    {
      title: 'When you click',
      note: 'The model each button starts with. You can pick another next to the button, for that press only.',
      features: features.filter((f) => f.starts === 'click'),
    },
    {
      title: 'On its own',
      note: 'The model used when skillcheck runs Claude without a click.',
      features: features.filter((f) => f.starts === 'auto'),
    },
  ].filter((g) => g.features.length);
}

/** "Opus 5.5 · $4 in / $20 out per million tokens", or the bare name when the price isn't known. */
export function modelOption(models: readonly ClaudeModel[], id: string): string {
  const m = models.find((x) => x.id === id);
  const label = modelLabel(models, id);
  return m && m.input_usd !== null && m.output_usd !== null
    ? `${label} · $${m.input_usd} in / $${m.output_usd} out`
    : label;
}

/**
 * What the same work would cost on model `to`, given what it costs on model `from`. Exact while both models
 * price output at the same multiple of input, as every offered model does; null when either price is unknown.
 */
export function scaledUsd(
  models: readonly ClaudeModel[],
  usd: number,
  from: string,
  to: string,
): number | null {
  const a = models.find((m) => m.id === from);
  const b = models.find((m) => m.id === to);
  if (!a?.input_usd || b?.input_usd === null || b?.input_usd === undefined) return null;
  return (usd * b.input_usd) / a.input_usd;
}

/** "Haiku 5.5 isn't offered here: the plugin eval's judge is Haiku…", or '' when every model is offered. */
export function neverText(models: readonly ClaudeModel[], f: ClaudeFeature): string {
  if (!f.never.length) return '';
  const names = f.never.map((id) => modelLabel(models, id)).join(' and ');
  return `${names} isn’t offered here: ${f.never_why}.`;
}

/** One rate that differs between skillcheck and Anthropic's pricing page (engine: skillcheck/price_feed.py). */
export interface PriceDifference {
  /** "app": the price list the screens use; "relay": the sealed box's, which enforces the spending cap. */
  readonly table: 'app' | 'relay';
  readonly model: string;
  /** "" for normal prompts, or "long prompts" for a model that costs more above a prompt size. */
  readonly band: string;
  readonly field: 'input' | 'write_5m' | 'write_1h' | 'cache_read' | 'output';
  readonly ours: number;
  readonly page: number;
}

export interface PriceCheck {
  readonly differ: readonly PriceDifference[];
  /** Models the page prices that skillcheck doesn't know, leaving out ones the page calls retired. */
  readonly new_on_page: readonly string[];
  /** Models skillcheck prices that the page no longer lists. */
  readonly gone_from_page: readonly string[];
  /** When skillcheck's prices were last copied from the page by hand. */
  readonly prices_as_of: string;
  readonly page: string;
}
