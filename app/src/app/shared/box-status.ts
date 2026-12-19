import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { BoxStore } from '../core/box.store';

/** Whether the sealed box can be used, with a button to build it when that is all it needs. */
@Component({
  selector: 'sc-box-status',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (box.building(); as job) {
      <span class="line">{{ job.progress.text || 'Building the sealed box…' }}</span>
      <button class="btn small" (click)="box.cancel(job.id)">Cancel build</button>
    } @else if (box.status(); as s) {
      @if (s.ready) {
        <span class="line ok">Sealed box is ready</span>
      } @else {
        <span class="line">{{ s.why }}</span>
        @if (s.can_build) {
          <button class="btn small" (click)="box.build()">Build the box</button>
          <span class="faint">
            Free. Docker ends up with about 700 MB more; nothing is installed on Windows.
          </span>
        } @else {
          <button class="btn small" (click)="box.refresh()">Look again</button>
        }
      }
    } @else {
      <span class="faint">Looking at the sealed box…</span>
    }
  `,
  styles: `
    :host {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px 10px;
      font-size: 13px;
    }
    .line {
      overflow-wrap: anywhere;
    }
    .ok {
      color: var(--good-ink);
    }
  `,
})
export class BoxStatusView {
  protected readonly box = inject(BoxStore);

  constructor() {
    void this.box.refresh();
  }
}
