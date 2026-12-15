import { ChangeDetectionStrategy, Component, ElementRef, input, viewChild } from '@angular/core';

let next = 0;

const GAP = 6;
const EDGE = 8;
const WIDTH = 320;
/** Below this much room under the button, the bubble opens above it. */
const ROOM = 180;

/** Where a bubble goes for a button at `r` in a `vw` × `vh` window: under it (or over it), never past an edge. */
export function placeBubble(
  r: Pick<DOMRect, 'left' | 'right' | 'top' | 'bottom'>,
  vw: number,
  vh: number,
): { left: number; top: number | null; bottom: number | null; width: number } {
  const width = Math.min(WIDTH, vw - 2 * EDGE);
  const left = Math.max(EDGE, Math.min(r.left, vw - EDGE - width));
  return vh - r.bottom >= ROOM
    ? { left, top: r.bottom + GAP, bottom: null, width }
    : { left, top: null, bottom: vh - r.top + GAP, width };
}

/**
 * A small ⓘ button that opens a short explanation: `<sc-info-tip label="Runs in">…words…</sc-info-tip>`.
 * The bubble is a native popover, so it sits above scrolling panes, closes on Esc or a click elsewhere,
 * and the button reports itself as expanded or not.
 */
@Component({
  selector: 'sc-info-tip',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <button
      type="button"
      class="tip"
      [attr.popovertarget]="id"
      [attr.aria-label]="'What does “' + label() + '” mean?'"
      [title]="'What does “' + label() + '” mean?'"
    >
      <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
        <circle cx="8" cy="8" r="7" fill="none" stroke="currentColor" stroke-width="1.4" />
        <circle cx="8" cy="4.9" r="1" fill="currentColor" />
        <path d="M8 7.2v4.6" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" />
      </svg>
    </button>
    <div #bubble class="bubble" popover [id]="id" (beforetoggle)="place($event)">
      <p class="title">{{ label() }}</p>
      <div class="words"><ng-content /></div>
    </div>
  `,
  styles: `
    :host {
      display: inline-flex;
      vertical-align: middle;
    }

    .tip {
      display: inline-grid;
      place-items: center;
      width: 24px;
      height: 24px;
      margin: -4px -2px -4px 0;
      padding: 0;
      border: 0;
      border-radius: 50%;
      background: transparent;
      color: var(--ink-2);
      cursor: help;
    }

    /* The ring hugs the icon, so it never covers the column name beside it. */
    .tip:focus-visible {
      outline-offset: -2px;
    }

    .tip:hover,
    .tip[aria-expanded='true'] {
      color: var(--accent);
      background: var(--hover);
    }

    .bubble {
      position: fixed;
      inset: auto;
      margin: 0;
      padding: 10px 12px;
      border: 1px solid var(--ring);
      border-radius: var(--radius-sm);
      background: var(--surface);
      color: var(--ink);
      box-shadow: var(--shadow);
      font-size: 13px;
      font-weight: 400;
      line-height: 1.5;
      letter-spacing: normal;
      text-transform: none;
      text-align: left;
      white-space: normal;
    }

    .title {
      margin: 0 0 4px;
      font-weight: 600;
    }

    .words {
      color: var(--ink-2);
    }

    .words ::ng-deep p {
      margin: 0 0 6px;
    }

    .words ::ng-deep p:last-child {
      margin-bottom: 0;
    }
  `,
})
export class InfoTip {
  /** The term being explained, e.g. the column name. */
  readonly label = input.required<string>();
  protected readonly id = `info-tip-${++next}`;
  private readonly host = viewChild.required<ElementRef<HTMLElement>>('bubble');

  protected place(event: Event): void {
    if ((event as ToggleEvent).newState !== 'open') return;
    const bubble = this.host().nativeElement;
    const button = bubble.previousElementSibling as HTMLElement;
    const at = placeBubble(button.getBoundingClientRect(), window.innerWidth, window.innerHeight);
    bubble.style.left = `${at.left}px`;
    bubble.style.width = `${at.width}px`;
    bubble.style.top = at.top === null ? 'auto' : `${at.top}px`;
    bubble.style.bottom = at.bottom === null ? 'auto' : `${at.bottom}px`;
  }
}
