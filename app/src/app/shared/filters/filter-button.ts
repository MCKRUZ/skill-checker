import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { FilterState } from './filter-state';

/** The small funnel beside a column's name: opens that column's filter, and fills in while one is on. */
@Component({
  selector: 'sc-filter-button',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <button
      type="button"
      class="funnel"
      [class.set]="words()"
      [attr.data-filter]="column()"
      aria-haspopup="dialog"
      [attr.aria-expanded]="isOpen()"
      [attr.aria-label]="label()"
      [title]="label()"
      (pointerdown)="wasOpen = isOpen()"
      (click)="toggle($event)"
    >
      <svg viewBox="0 0 16 16" width="13" height="13" aria-hidden="true">
        <path
          d="M2 3h12L9.6 8.4V13l-3.2-1.6v-3z"
          [attr.fill]="words() ? 'currentColor' : 'none'"
          stroke="currentColor"
          stroke-width="1.5"
          stroke-linejoin="round"
        />
      </svg>
    </button>
  `,
  styleUrl: './filter-button.scss',
})
export class FilterButton<T> {
  readonly filters = input.required<FilterState<T>>();
  /** The column's id. */
  readonly column = input.required<string>();

  protected readonly words = computed(() => this.filters().words(this.column()));
  protected readonly isOpen = computed(() => this.filters().editing()?.id === this.column());
  protected readonly label = computed(() => {
    const name = this.filters()
      .columns()
      .find((c) => c.id === this.column())?.header;
    return this.words() ? `Filter ${name}: ${this.words()}` : `Filter ${name}`;
  });
  /** The popover closes itself on the press, before the click arrives; without this the click would reopen it. */
  protected wasOpen = false;

  protected toggle(event: Event): void {
    if (this.wasOpen || this.isOpen()) this.filters().close();
    else this.filters().open(this.column(), event.currentTarget as HTMLElement);
    this.wasOpen = false;
  }
}
