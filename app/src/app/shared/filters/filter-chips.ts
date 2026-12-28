import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { FilterEditor } from './filter-editor';
import { FilterState } from './filter-state';

/**
 * The filters that are on, each with its words and a way to take it off, then how many rows are left. A list with no
 * column headers sets `all`, and every column gets a named button here instead of a funnel. Put exactly one beside
 * each table or list: it also holds the popover that every filter button opens.
 */
@Component({
  selector: 'sc-filter-chips',
  imports: [FilterEditor],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let f = filters();
    @for (c of shown(); track c.id) {
      @let words = f.words(c.id);
      @if (words) {
        <span class="on">
          <button
            type="button"
            class="edit"
            [attr.data-filter]="c.id"
            aria-haspopup="dialog"
            (pointerdown)="held = f.editing()?.id ?? ''"
            (click)="toggle(c.id, $event)"
          >
            {{ c.header }}: <b>{{ words }}</b>
          </button>
          <button
            type="button"
            class="off"
            [attr.aria-label]="'Remove the ' + c.header + ' filter'"
            [title]="'Remove the ' + c.header + ' filter'"
            (click)="f.set(c.id, null)"
          >
            ×
          </button>
        </span>
      } @else {
        <button
          type="button"
          class="name"
          [attr.data-filter]="c.id"
          aria-haspopup="dialog"
          (pointerdown)="held = f.editing()?.id ?? ''"
          (click)="toggle(c.id, $event)"
        >
          {{ c.header }}<span aria-hidden="true">▾</span>
        </button>
      }
    }
    @if (hidden().length) {
      <button
        type="button"
        class="name"
        aria-haspopup="dialog"
        title="Filter by a column that isn’t on screen"
        (pointerdown)="held = listOpen() ? LIST : ''"
        (click)="toggleList($event)"
      >
        More filters<span aria-hidden="true">▾</span>
      </button>
    }
    @if (f.count()) {
      <span class="tally" role="status">{{ f.kept().length }} of {{ f.rows().length }} shown</span>
      <button type="button" class="btn small ghost clear" (click)="f.clear()">Clear filters</button>
    }
    <sc-filter-editor [filters]="f" />
  `,
  styleUrl: './filter-chips.scss',
})
export class FilterChips<T> {
  readonly filters = input.required<FilterState<T>>();
  /** Shows a button for every column, for a list with no headers to put them in. */
  readonly all = input(false);
  /** Columns that are hidden or folded away, so have no header button right now. */
  readonly offscreen = input<readonly string[]>([]);

  protected readonly shown = computed(() =>
    this.all() ? this.filters().columns() : this.filters().active(),
  );
  protected readonly hidden = computed(() =>
    this.offscreen().filter((id) => !this.filters().get(id)),
  );
  /** The filter open when the press began: the press closes it, so the click mustn't reopen it. */
  protected held = '';
  protected readonly LIST = '(list)';
  protected readonly listOpen = computed(() => {
    const e = this.filters().editing();
    return !!e && e.id === null;
  });

  protected toggleList(event: Event): void {
    if (this.held === this.LIST || this.listOpen()) this.filters().close();
    else this.filters().openList(this.hidden(), event.currentTarget as HTMLElement);
    this.held = '';
  }

  protected toggle(id: string, event: Event): void {
    if (this.held === id || this.filters().editing()?.id === id) this.filters().close();
    else this.filters().open(id, event.currentTarget as HTMLElement);
    this.held = '';
  }
}
