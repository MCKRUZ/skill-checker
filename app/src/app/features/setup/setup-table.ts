import { ChangeDetectionStrategy, Component, computed, input, output } from '@angular/core';
import { RouterLink } from '@angular/router';
import { SetupFix, SetupItem, SetupRow } from '../../core/setup-models';
import { FilterButton } from '../../shared/filters/filter-button';
import { FilterChips } from '../../shared/filters/filter-chips';
import { FilterState } from '../../shared/filters/filter-state';
import { Column, cell, columns, filterColumns } from './setup-words';

const NUMERIC = ['tokens', 'dollars', 'when', 'ms', 'seconds'];

/** The rows behind one item on Your setup, each with its fix when there is one. */
@Component({
  selector: 'sc-setup-table',
  imports: [RouterLink, FilterButton, FilterChips],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <sc-filter-chips class="above" [filters]="filters" />
    <div class="scroll-x">
      <table class="data">
        <thead>
          <tr>
            @for (c of columns(); track c.key) {
              <th scope="col" [class.num]="numeric(c)">
                {{ c.label }} <sc-filter-button [filters]="filters" [column]="c.key" />
              </th>
            }
            @if (fixable()) {
              <th scope="col"><span class="sr-only">Fix</span></th>
            }
          </tr>
        </thead>
        <tbody>
          @for (row of filters.kept(); track $index) {
            <tr>
              @for (c of columns(); track c.key) {
                <td [class.mono]="c.kind === 'mono'" [class.num]="numeric(c)">
                  @if (c.kind === 'skill' && row['board_id']) {
                    <a [routerLink]="['/skills', row['board_id']]">{{ cell(row, c) }}</a>
                  } @else {
                    {{ cell(row, c) }}
                  }
                </td>
              }
              @if (fixable()) {
                <td class="act">
                  @if (row.fix; as f) {
                    <button
                      type="button"
                      class="btn small"
                      [disabled]="busy()"
                      (click)="ask.emit({ fix: f, name: rowName(row) })"
                    >
                      {{ f.label }}
                    </button>
                  }
                </td>
              }
            </tr>
          }
        </tbody>
      </table>
    </div>
  `,
  styles: `
    .scroll-x {
      overflow-x: auto;
    }
    td.act {
      text-align: right;
      white-space: nowrap;
    }
    td.mono {
      max-width: 52ch;
      overflow-wrap: anywhere;
    }
  `,
})
export class SetupTable {
  readonly item = input.required<SetupItem>();
  readonly busy = input(false);
  /** A row's fix was pressed, with the row's name for the question that follows. */
  readonly ask = output<{ readonly fix: SetupFix; readonly name: string }>();

  protected readonly columns = computed(() => columns(this.item()));
  private readonly filterable = computed(() => filterColumns(this.item()));
  protected readonly filters = new FilterState(
    () => this.filterable(),
    () => this.item().rows,
  );
  protected readonly fixable = computed(
    () => this.item().group === 'unused' || this.item().id === 'slow_hooks',
  );
  protected readonly cell = cell;

  protected numeric(c: Column): boolean {
    return NUMERIC.includes(c.kind ?? '');
  }

  protected rowName(row: SetupRow): string {
    return String(row['name'] ?? row['command'] ?? row['title'] ?? '');
  }
}
