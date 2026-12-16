import { ChangeDetectionStrategy, Component, computed, input, signal } from '@angular/core';

/** One column: its value sets the height; its lines are what the tooltip and screen readers say about it. */
export interface Column {
  readonly key: string;
  readonly value: number;
  /** Shown under the axis when set; most columns leave it empty so the axis stays readable. */
  readonly tick: string;
  readonly title: string;
  readonly lines: readonly string[];
}

const KEYS: Readonly<Record<string, (at: number, last: number) => number>> = {
  ArrowLeft: (at) => at - 1,
  ArrowRight: (at) => at + 1,
  Home: () => 0,
  End: (_at, last) => last,
};

/**
 * A single-series column chart: one hue, thin columns on one baseline, a recessive grid, and one tooltip that follows
 * the pointer or the arrow keys. The table view lives with the caller.
 */
@Component({
  selector: 'sc-columns-chart',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="chart" [style.height.px]="height()">
      <div class="grid" aria-hidden="true">
        <span class="line top"
          ><span class="label">{{ maxText() }}</span></span
        >
        <span class="line mid"
          ><span class="label">{{ midText() }}</span></span
        >
        <span class="line base"></span>
      </div>
      <div
        class="plot"
        role="group"
        tabindex="0"
        [attr.aria-label]="label() + '. Use the arrow keys to read each column.'"
        (keydown)="move($event)"
        (pointerleave)="active.set(-1)"
        (blur)="active.set(-1)"
      >
        @for (c of columns(); track c.key; let i = $index) {
          <div class="slot" [class.on]="i === active()" (pointerenter)="active.set(i)">
            <span class="bar" [style.height.%]="share(c.value)" [class.zero]="!c.value"></span>
          </div>
        }
        @if (shown(); as s) {
          <div class="tip" [style.left.%]="tipAt().at" [class.before]="tipAt().before" role="status">
            <strong>{{ s.lines[0] }}</strong>
            <span class="title">{{ s.title }}</span>
            @for (line of s.lines.slice(1); track $index) {
              <span>{{ line }}</span>
            }
          </div>
        }
      </div>
    </div>
    <div class="ticks" aria-hidden="true">
      @for (c of columns(); track c.key) {
        <span class="tick">{{ c.tick }}</span>
      }
    </div>
  `,
  styleUrl: './columns-chart.scss',
})
export class ColumnsChart {
  readonly columns = input.required<readonly Column[]>();
  readonly label = input.required<string>();
  readonly format = input<(n: number) => string>((n) => String(n));
  readonly height = input(180);

  protected readonly active = signal(-1);
  private readonly max = computed(() => Math.max(0, ...this.columns().map((c) => c.value)));
  protected readonly maxText = computed(() => (this.max() ? this.format()(this.max()) : ''));
  protected readonly midText = computed(() => (this.max() ? this.format()(this.max() / 2) : ''));
  protected readonly shown = computed(() => this.columns()[this.active()] ?? null);
  protected readonly tipAt = computed(() => {
    const n = this.columns().length;
    const i = this.active();
    const before = n > 0 && (i + 0.5) / n > 0.5;
    const edge = before ? i : i + 1;
    return { at: n ? (edge / n) * 100 : 50, before };
  });

  protected share(value: number): number {
    return this.max() ? (value / this.max()) * 100 : 0;
  }

  protected move(event: KeyboardEvent): void {
    const go = KEYS[event.key];
    const last = this.columns().length - 1;
    if (!go || last < 0) return;
    event.preventDefault();
    const from = this.active() < 0 ? (event.key === 'ArrowLeft' ? last + 1 : -1) : this.active();
    this.active.set(Math.min(last, Math.max(0, go(from, last))));
  }
}
