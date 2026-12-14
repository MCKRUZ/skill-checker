import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { Verdict } from '../core/models';

const LOOK: Record<
  Verdict,
  { readonly label: string; readonly color: string; readonly ink: string; readonly mark: string }
> = {
  PASS: { label: 'Pass', color: 'var(--good)', ink: 'var(--good-ink)', mark: '✓' },
  REVIEW: { label: 'Review', color: 'var(--warning)', ink: 'var(--warning-ink)', mark: '!' },
  BLOCK: { label: 'Block', color: 'var(--critical)', ink: 'var(--critical-ink)', mark: '✕' },
  INCOMPLETE: {
    label: 'Incomplete',
    color: 'var(--incomplete)',
    ink: 'var(--incomplete)',
    mark: '…',
  },
};

/** The verdict as a colored badge. Color is never the only signal: the word and a mark are always shown. */
@Component({
  selector: 'sc-verdict',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (look(); as l) {
      <span class="badge" [class.lg]="size() === 'lg'" [style.--c]="l.color" [style.--i]="l.ink">
        <span class="mark" aria-hidden="true">{{ l.mark }}</span
        >{{ l.label }}
      </span>
    } @else {
      <span class="badge none">Not checked</span>
    }
  `,
  styles: `
    .badge {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 12px;
      font-weight: 600;
      padding: 2px 9px 2px 3px;
      border-radius: 999px;
      color: var(--i);
      background: color-mix(in srgb, var(--c) 14%, transparent);
      white-space: nowrap;
    }
    .mark {
      width: 16px;
      height: 16px;
      border-radius: 50%;
      background: var(--c);
      color: #fff;
      display: grid;
      place-items: center;
      font-size: 10px;
      line-height: 1;
    }
    .badge.none {
      padding: 2px 9px;
      color: var(--ink-3);
      background: var(--hover);
      font-weight: 500;
    }
    .badge.lg {
      font-size: 22px;
      padding: 4px 16px 4px 5px;
      gap: 10px;
    }
    .badge.lg .mark {
      width: 30px;
      height: 30px;
      font-size: 16px;
    }
  `,
})
export class VerdictBadge {
  readonly verdict = input<Verdict | '' | null | undefined>(null);
  readonly size = input<'sm' | 'lg'>('sm');
  protected readonly look = computed(() => {
    const v = this.verdict();
    return v ? LOOK[v] : null;
  });
}
