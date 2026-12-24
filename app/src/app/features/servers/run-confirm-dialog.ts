import {
  ChangeDetectionStrategy,
  Component,
  ElementRef,
  Injector,
  afterNextRender,
  inject,
  output,
  signal,
  viewChild,
} from '@angular/core';
import { ServerTestConfirm } from '../../core/server-models';
import { TestAsk } from './server-detail';

/**
 * Asks before a connection test runs a project's server that isn't approved yet: why it asks, and exactly what would
 * run. Cancel is focused first; focus goes back to the button that opened it.
 */
@Component({
  selector: 'sc-run-confirm-dialog',
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './run-confirm-dialog.html',
  styleUrl: './run-confirm-dialog.scss',
})
export class RunConfirmDialog {
  /** The user chose "Run it"; the page tests again with `confirmed: true`. */
  readonly confirmed = output<TestAsk>();
  /** The dialog closed and the button that opened it is gone; the page decides where focus goes. */
  readonly lostFocus = output<void>();

  private readonly injector = inject(Injector);
  private readonly dialog = viewChild.required<ElementRef<HTMLDialogElement>>('dialog');
  private readonly cancelButton = viewChild.required<ElementRef<HTMLButtonElement>>('cancel');

  protected readonly ask = signal<(TestAsk & Omit<ServerTestConfirm, 'needs_confirm'>) | null>(
    null,
  );
  private opener: HTMLElement | null = null;

  open(ask: TestAsk, confirm: ServerTestConfirm): void {
    this.opener = ask.opener ?? (document.activeElement as HTMLElement | null);
    this.ask.set({ ...ask, runs: confirm.runs, reason: confirm.reason });
    const dialog = this.dialog().nativeElement;
    if (!dialog.open) dialog.showModal();
    afterNextRender(
      () => {
        if (dialog.open) this.cancelButton().nativeElement.focus();
      },
      { injector: this.injector },
    );
  }

  protected run(): void {
    const a = this.ask();
    if (!a) return;
    this.confirmed.emit({ server: a.server, opener: a.opener, model: a.model });
    this.close();
  }

  protected close(): void {
    this.dialog().nativeElement.close();
  }

  /** Esc, Cancel and Run it all end here. */
  protected closed(): void {
    const opener = this.opener;
    this.opener = null;
    this.ask.set(null);
    if (opener?.isConnected) opener.focus();
    else this.lostFocus.emit();
  }
}
