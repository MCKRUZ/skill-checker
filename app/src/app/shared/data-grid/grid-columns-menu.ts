import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  inject,
  input,
  output,
} from '@angular/core';
import { placeBubble } from '../info-tip';
import { GridColumn } from './grid-model';

let next = 0;

/**
 * The shared table's Columns button and menu: show or hide each column, move it left or right, or put the
 * whole table back as it was. A native popover, so it sits above the panes and closes on Esc or a click away.
 */
@Component({
  selector: 'sc-grid-columns-menu',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <button type="button" class="btn small ghost" [attr.popovertarget]="id">Columns</button>
    <div class="menu" popover [id]="id" (toggle)="place($event)">
      <p class="title">Columns</p>
      <p class="hint">Drag a column’s name to move it, or its right edge to resize it.</p>
      <ul>
        @for (c of columns(); track c.id; let first = $first, last = $last) {
          <li>
            <label class="check">
              <input
                type="checkbox"
                [checked]="!hidden().includes(c.id)"
                [disabled]="c.hideable === false || c.id === lead()"
                (change)="toggle.emit(c.id)"
              />
              {{ c.header }}
            </label>
            <button
              type="button"
              class="move"
              [disabled]="first"
              [attr.aria-label]="'Move ' + c.header + ' left'"
              (click)="move.emit({ id: c.id, by: -1 })"
            >
              ↑
            </button>
            <button
              type="button"
              class="move"
              [disabled]="last"
              [attr.aria-label]="'Move ' + c.header + ' right'"
              (click)="move.emit({ id: c.id, by: 1 })"
            >
              ↓
            </button>
          </li>
        }
      </ul>
      <button type="button" class="btn small ghost" (click)="reset.emit()">Reset the table</button>
    </div>
  `,
  styleUrl: './grid-columns-menu.scss',
})
export class GridColumnsMenu<T> {
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef);

  /** Every column in the person's order, shown or not. */
  readonly columns = input<readonly GridColumn<T>[]>([]);
  readonly hidden = input<readonly string[]>([]);
  /** The row's own column, which stays. */
  readonly lead = input('');

  readonly toggle = output<string>();
  readonly move = output<{ id: string; by: number }>();
  readonly reset = output<void>();

  protected readonly id = `grid-columns-${next++}`;

  /** Opens the menu under its button, inside the window. */
  protected place(event: Event): void {
    if ((event as ToggleEvent).newState !== 'open') return;
    const button = this.host.nativeElement.querySelector('button');
    if (!button) return;
    const at = placeBubble(button.getBoundingClientRect(), window.innerWidth, window.innerHeight);
    Object.assign((event.target as HTMLElement).style, {
      left: `${at.left}px`,
      top: at.top === null ? 'auto' : `${at.top}px`,
      bottom: at.bottom === null ? 'auto' : `${at.bottom}px`,
    });
  }
}
