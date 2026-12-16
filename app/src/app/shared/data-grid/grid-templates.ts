import { Directive, TemplateRef, inject, input } from '@angular/core';

export interface GridCellContext<T> {
  readonly $implicit: T;
  /** True when the table is too narrow for its 'wide' columns, which are then left out. */
  readonly folded: boolean;
}

/**
 * How a column's cells look: `<ng-template scGridCell="runs" [scGridCellOf]="rows" let-s>…</ng-template>`.
 * `scGridCellOf` only tells the template the row type; a column with no template shows its words.
 */
@Directive({ selector: 'ng-template[scGridCell]' })
export class GridCell<T> {
  readonly column = input.required<string>({ alias: 'scGridCell' });
  readonly of = input<readonly T[]>([], { alias: 'scGridCellOf' });
  readonly template = inject<TemplateRef<GridCellContext<T>>>(TemplateRef);

  static ngTemplateContextGuard<T>(_dir: GridCell<T>, ctx: unknown): ctx is GridCellContext<T> {
    return true;
  }
}

/** What a column means, shown in an ⓘ bubble beside its name: `<ng-template scGridTip="runs">…</ng-template>`. */
@Directive({ selector: 'ng-template[scGridTip]' })
export class GridTip {
  readonly column = input.required<string>({ alias: 'scGridTip' });
  readonly template = inject<TemplateRef<unknown>>(TemplateRef);
}
