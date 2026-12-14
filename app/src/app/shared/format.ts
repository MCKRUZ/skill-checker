import { Pipe, PipeTransform } from '@angular/core';
import { Stage } from '../core/models';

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

/** Where a skill came from, in a few words (a repo, a folder, the library). */
export function originLabel(origin: Readonly<Record<string, unknown>>): string {
  if (origin['type'] === 'github') {
    const path = origin['rel'] && origin['rel'] !== '.' ? `/${String(origin['rel'])}` : '';
    return `${String(origin['owner'])}/${String(origin['repo'])}${path}`;
  }
  const parts = String(origin['path'] ?? origin['input'] ?? '').split(/[\\/]+/).filter(Boolean);
  return parts.length > 2 ? `…/${parts.slice(-2).join('/')}` : parts.join('/');
}
