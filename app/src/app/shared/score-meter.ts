import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';

/** A 0-100 score as a number and a bar. "—" when the check behind it didn't run. */
@Component({
  selector: 'sc-score',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="meter" [class.compact]="compact()">
      <div class="top">
        <span class="label">{{ label() }}</span>
        <span class="value">
          @if (value() === null) {
            <span class="faint">—</span>
          } @else {
            {{ rounded() }}<small>/100</small>
          }
        </span>
      </div>
      <div
        class="track"
        role="meter"
        [attr.aria-label]="label()"
        aria-valuemin="0"
        aria-valuemax="100"
        [attr.aria-valuenow]="value() ?? undefined"
      >
        <div class="fill" [style.width.%]="value() ?? 0" [style.background]="color()"></div>
      </div>
    </div>
  `,
  styles: `
    .top {
      display: flex;
      align-items: baseline;
      justify-content: space-between;
      gap: 8px;
    }
    .label {
      color: var(--ink-2);
      font-size: 12px;
    }
    .value {
      font-size: 22px;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }
    .value small {
      font-size: 12px;
      font-weight: 400;
      color: var(--ink-3);
      margin-left: 1px;
    }
    .track {
      height: 6px;
      border-radius: 3px;
      background: var(--grid);
      margin-top: 6px;
      overflow: hidden;
    }
    .fill {
      height: 100%;
      border-radius: 3px;
      transition: width 0.4s ease;
    }
    .compact .value {
      font-size: 13px;
    }
    .compact .label {
      font-size: 12px;
    }
    .compact .track {
      height: 4px;
      margin-top: 3px;
    }
  `,
})
export class ScoreMeter {
  readonly label = input.required<string>();
  readonly value = input<number | null | undefined>(null);
  readonly compact = input(false);
  protected readonly rounded = computed(() => Math.round(this.value() ?? 0));
  protected readonly color = computed(() => {
    const v = this.value() ?? 0;
    return v >= 85
      ? 'var(--good)'
      : v >= 70
        ? 'var(--warning)'
        : v >= 50
          ? 'var(--serious)'
          : 'var(--critical)';
  });
}
