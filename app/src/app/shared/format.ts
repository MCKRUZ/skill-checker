import { Pipe, PipeTransform } from '@angular/core';
import { PipelineOutcome, Stage } from '../core/models';

export const STAGE_LABEL: Record<Stage, string> = {
  imported: 'Imported',
  checking: 'Checking',
  needs_review: 'Needs review',
  improving: 'Improving',
  approved: 'Approved',
  blocked: 'Blocked',
  installed: 'Installed',
};

export function relativeTime(iso: string | Date | null | undefined, now = Date.now()): string {
  if (!iso) return '';
  const t = typeof iso === 'string' ? Date.parse(iso) : iso.getTime();
  if (Number.isNaN(t)) return '';
  const s = Math.round((now - t) / 1000);
  if (s < 45) return 'just now';
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.round(h / 24);
  return d === 1 ? 'yesterday' : `${d} days ago`;
}

/** With its first letter in upper case. */
export function capital(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** A time as a number, for sorting and date filters; null when there is none. */
export function timeOf(iso: string | null | undefined): number | null {
  const t = iso ? Date.parse(iso) : Number.NaN;
  return Number.isNaN(t) ? null : t;
}

@Pipe({ name: 'ago' })
export class AgoPipe implements PipeTransform {
  transform(value: string | Date | null | undefined): string {
    return relativeTime(value);
  }
}

@Pipe({ name: 'stage' })
export class StagePipe implements PipeTransform {
  transform(value: Stage): string {
    return STAGE_LABEL[value] ?? value;
  }
}

/** What a workflow run ended with, in words a person would use. */
export const OUTCOME_LABEL: Record<PipelineOutcome, string> = {
  running: 'Workflow running',
  approved: 'Workflow: approved',
  blocked: 'Workflow: blocked',
  incomplete: 'Workflow: too few checkers ran',
  needs_review: 'Workflow: needs your review',
  no_progress: 'Workflow: improving stopped helping',
  nothing_to_change: 'Workflow: nothing worth changing',
  maker_failed: 'Workflow: improving made no change',
  cancelled: 'Workflow cancelled',
  error: 'Workflow failed',
};

@Pipe({ name: 'outcome' })
export class OutcomePipe implements PipeTransform {
  transform(value: PipelineOutcome): string {
    return OUTCOME_LABEL[value] ?? value;
  }
}

export function dollars(value: number | null | undefined): string {
  return value == null ? '' : `$${value.toFixed(value < 0.1 ? 3 : 2)}`;
}

/** Where a skill came from, in a few words (a repo, a folder, the library). */
export function originLabel(origin: Readonly<Record<string, unknown>>): string {
  if (origin['type'] === 'made') return `Written by ${String(origin['maker'] ?? 'a maker')}`;
  if (origin['type'] === 'github') {
    const path = origin['rel'] && origin['rel'] !== '.' ? `/${String(origin['rel'])}` : '';
    return `${String(origin['owner'])}/${String(origin['repo'])}${path}`;
  }
  const parts = String(origin['path'] ?? origin['input'] ?? '')
    .split(/[\\/]+/)
    .filter(Boolean);
  return parts.length > 2 ? `…/${parts.slice(-2).join('/')}` : parts.join('/');
}
