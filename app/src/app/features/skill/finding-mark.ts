import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { CheckReport, Finding, FindingRef } from '../../core/models';
import { Notifier } from '../../core/notifier';

/** One finding's "checked, not a problem" mark: make it with a reason, or take it back. The engine scores the saved
 * report again and sends it back, so the verdict on screen changes at once. */
@Component({
  selector: 'sc-finding-mark',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (finding().checked) {
      <p><strong>You checked this:</strong> {{ finding().checked }}</p>
      <button class="btn small" [disabled]="busy()" (click)="send('marks.remove', [ref()])">
        Count it again
      </button>
    } @else if (!asking()) {
      <button class="btn small" (click)="asking.set(true)">Checked, not a problem…</button>
    } @else {
      <form (submit)="$event.preventDefault(); save()">
        <label>
          Why is it not a problem?
          <textarea
            rows="2"
            maxlength="500"
            [value]="reason()"
            (input)="reason.set($any($event.target).value)"
          ></textarea>
        </label>
        @if (alike().length) {
          <label class="also">
            <input
              type="checkbox"
              [checked]="all()"
              (change)="all.set($any($event.target).checked)"
            />
            I also read the {{ alike().length }}
            {{ alike().length === 1 ? 'other one' : 'others' }} like this:
            <span class="mono">{{ places() }}</span>
          </label>
        }
        <p class="faint">
          The verdict stops counting it, in this report and the next checks, until the flagged file,
          a script or a document it mentions changes.
        </p>
        <button class="btn small primary" type="submit" [disabled]="busy() || !reason().trim()">
          Save
        </button>
        <button class="btn small ghost" type="button" (click)="asking.set(false)">Cancel</button>
      </form>
    }
  `,
  styles: `
    :host {
      display: block;
      margin-top: 8px;
    }
    textarea {
      display: block;
      width: 100%;
      margin: 4px 0 8px;
    }
    .also {
      display: block;
      margin-bottom: 8px;
      word-break: break-word;
    }
    p {
      margin: 4px 0 8px;
    }
  `,
})
export class FindingMark {
  readonly checkId = input.required<string>();
  readonly finding = input.required<Finding>();
  readonly ref = input.required<FindingRef>();
  /** Unmarked findings from the same checker with the same rule and severity, in other places. */
  readonly alike = input<readonly { readonly ref: FindingRef; readonly where: string }[]>([]);
  readonly changed = output<CheckReport>();

  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  protected readonly asking = signal(false);
  protected readonly reason = signal('');
  protected readonly all = signal(false);
  protected readonly busy = signal(false);
  protected readonly places = computed(() =>
    this.alike()
      .map((a) => a.where)
      .join(', '),
  );

  protected save(): Promise<void> {
    const others = this.all() ? this.alike().map((a) => a.ref) : [];
    return this.send('marks.add', [this.ref(), ...others], { reason: this.reason().trim() });
  }

  protected async send(
    method: 'marks.add' | 'marks.remove',
    findings: readonly FindingRef[],
    more: Readonly<Record<string, string>> = {},
  ): Promise<void> {
    this.busy.set(true);
    try {
      const report = await this.engine.call<CheckReport>(method, {
        check_id: this.checkId(),
        findings,
        ...more,
      });
      this.asking.set(false);
      this.reason.set('');
      this.all.set(false);
      this.changed.emit(report);
    } catch (e) {
      this.notify.error('Could not save the mark', e);
    } finally {
      this.busy.set(false);
    }
  }
}
