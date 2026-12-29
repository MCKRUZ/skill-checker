import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  afterRenderEffect,
  computed,
  input,
  linkedSignal,
  viewChild,
} from '@angular/core';
import { NumberRange } from '../data-grid/grid-model';
import { placeBubble } from '../info-tip';
import { RANGES, WHEN_LABEL, When } from './filter-model';
import { FilterState } from './filter-state';

/** With more values than this, a choice filter gets a box to find one. */
const MANY = 10;
const EDGE = 8;
/** jsdom, and a browser too old for popovers, has neither call. */
type Popover = Partial<Pick<HTMLElement, 'showPopover' | 'hidePopover'>>;

/**
 * The popover that edits one column's filter, changing the table as you go. A native popover, so it sits above the
 * panes and closes on Esc or a click away. It lives beside the table, not in the header cell it opens from: header
 * cells can be dragged, and dragging across a box inside one would move the column instead of selecting text.
 */
@Component({
  selector: 'sc-filter-editor',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './filter-editor.html',
  styleUrl: './filter-editor.scss',
})
export class FilterEditor<T> {
  readonly filters = input.required<FilterState<T>>();
  private readonly box = viewChild.required<ElementRef<HTMLElement>>('box');

  protected readonly editing = computed(() => this.filters().editing());
  protected readonly column = computed(() => {
    const id = this.editing()?.id;
    return this.filters()
      .columns()
      .find((c) => c.id === id);
  });
  /** The columns to pick from, when it opened as a list. */
  protected readonly picks = computed(() => {
    const e = this.editing();
    return e && e.id === null
      ? this.filters()
          .columns()
          .filter((c) => e.ids.includes(c.id))
      : [];
  });
  protected readonly filter = computed(() => {
    const c = this.column();
    return c ? this.filters().get(c.id) : null;
  });

  // ---------------------------------------------------------------- values to tick
  private readonly options = computed(() => {
    const c = this.column();
    return c?.filter === 'choice' ? this.filters().choices(c) : [];
  });
  protected readonly many = computed(() => this.options().length > MANY);
  /** Typed to find a value; empty again for the next column. */
  protected readonly find = linkedSignal({
    source: () => this.column()?.id,
    computation: () => '',
  });
  protected readonly found = computed(() => {
    const t = this.find().trim().toLowerCase();
    return this.options().filter((o) => o.value.toLowerCase().includes(t));
  });

  // ---------------------------------------------------------------- numbers and dates
  protected readonly ranges = computed(() => this.column()?.ranges ?? RANGES);
  /** Some row has no value here, so "never" or "no number" is worth offering. */
  protected readonly gaps = computed(() => {
    const c = this.column();
    return (
      !!c &&
      this.filters()
        .rows()
        .some((r) => c.value(r) === null)
    );
  });
  protected readonly whens = computed(() =>
    (['7', '30', '90', 'not30', 'not90', 'never'] as const)
      .filter((w) => w !== 'never' || this.gaps() || this.isWhen(w))
      .map((when) => ({ when, label: WHEN_LABEL[when] })),
  );

  constructor() {
    afterRenderEffect(() => {
      const e = this.editing();
      const box = this.box().nativeElement;
      const pop = box as Popover;
      // jsdom has no popovers, and doesn't know the selector either.
      const open = !!pop.showPopover && box.matches(':popover-open');
      if (!e) {
        if (open) pop.hidePopover?.();
        return;
      }
      const at = placeBubble(e.from.getBoundingClientRect(), window.innerWidth, window.innerHeight);
      const room = window.innerHeight - EDGE - (at.top ?? at.bottom ?? 0);
      Object.assign(box.style, {
        left: `${at.left}px`,
        top: at.top === null ? 'auto' : `${at.top}px`,
        bottom: at.bottom === null ? 'auto' : `${at.bottom}px`,
        maxHeight: `${room}px`,
      });
      if (!open) pop.showPopover?.();
      const first =
        box.querySelector<HTMLElement>('[aria-pressed="true"]') ??
        box.querySelector<HTMLElement>('input, .list button, .ranges button');
      first?.focus();
    });
  }

  /**
   * Esc or a click away is closing it. Heard before it closes, not after: a click on another filter's button closes
   * this one first, and hearing about it late would close the filter that click just opened.
   */
  protected toggled(event: Event): void {
    if ((event as ToggleEvent).newState === 'closed') this.filters().close();
  }

  protected pick(id: string): void {
    const from = this.editing()?.from;
    if (from) this.filters().open(id, from);
  }

  protected isPicked(value: string): boolean {
    const f = this.filter();
    return f?.kind === 'choice' && f.picked.includes(value);
  }

  protected tick(id: string, value: string): void {
    const f = this.filter();
    const picked = f?.kind === 'choice' ? f.picked : [];
    this.filters().set(id, {
      kind: 'choice',
      picked: picked.includes(value) ? picked.filter((v) => v !== value) : [...picked, value],
    });
  }

  protected typed(): string {
    const f = this.filter();
    return f?.kind === 'text' ? f.text : '';
  }

  protected bound(end: 'min' | 'max'): number | null {
    const f = this.filter();
    return f?.kind === 'number' ? f[end] : null;
  }

  protected setBound(id: string, end: 'min' | 'max', box: HTMLInputElement): void {
    // Half-typed, like "1.": leave the box alone until it is a number.
    if (box.validity.badInput) return;
    const n = box.value === '' ? null : Number(box.value);
    this.filters().set(id, {
      kind: 'number',
      min: this.bound('min'),
      max: this.bound('max'),
      [end]: n,
    });
  }

  protected isRange(r: NumberRange): boolean {
    const f = this.filter();
    return f?.kind === 'number' && !f.missing && f.min === r.min && f.max === r.max;
  }

  /** A range already on comes off. */
  protected setRange(id: string, r: NumberRange): void {
    const { min, max } = r;
    this.filters().set(id, this.isRange(r) ? null : { kind: 'number', min, max });
  }

  protected isMissing(): boolean {
    const f = this.filter();
    return f?.kind === 'number' && !!f.missing;
  }

  protected setMissing(id: string): void {
    this.filters().set(
      id,
      this.isMissing() ? null : { kind: 'number', min: null, max: null, missing: true },
    );
  }

  protected isWhen(when: When): boolean {
    const f = this.filter();
    return f?.kind === 'date' && f.when === when;
  }

  protected setWhen(id: string, when: When): void {
    this.filters().set(id, this.isWhen(when) ? null : { kind: 'date', when });
  }
}
