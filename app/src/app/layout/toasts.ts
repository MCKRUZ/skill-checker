import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { Notifier } from '../core/notifier';

@Component({
  selector: 'sc-toasts',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="stack" role="status" aria-live="polite">
      @for (t of notifier.toasts(); track t.id) {
        <div class="toast" [class]="t.tone">
          <div class="grow">
            <strong>{{ t.title }}</strong>
            @if (t.detail) {
              <div class="detail">{{ t.detail }}</div>
            }
          </div>
          <button class="btn ghost small" (click)="notifier.dismiss(t.id)" aria-label="Dismiss">
            ✕
          </button>
        </div>
      }
    </div>
  `,
  styles: `
    .stack {
      position: fixed;
      bottom: 16px;
      left: 50%;
      transform: translateX(-50%);
      display: flex;
      flex-direction: column;
      gap: 8px;
      z-index: 50;
      width: min(520px, 90vw);
    }
    .toast {
      display: flex;
      gap: 10px;
      align-items: flex-start;
      background: var(--surface);
      border: 1px solid var(--ring);
      border-left: 4px solid var(--accent);
      border-radius: var(--radius-sm);
      padding: 10px 12px;
      box-shadow: var(--shadow);
    }
    .toast.good {
      border-left-color: var(--good);
    }
    .toast.bad {
      border-left-color: var(--critical);
    }
    .grow {
      flex: 1;
      min-width: 0;
    }
    .detail {
      color: var(--ink-2);
      font-size: 12.5px;
      margin-top: 2px;
      word-break: break-word;
    }
  `,
})
export class Toasts {
  protected readonly notifier = inject(Notifier);
}
