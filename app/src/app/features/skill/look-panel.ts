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
import { CheckReport, Finding, FindingRef, LookAnswer, SkillResult } from '../../core/models';
import { Notifier } from '../../core/notifier';
import { SecondLook } from './second-look';

interface Row {
  readonly finding: Finding;
  readonly ref: FindingRef;
  readonly display: string;
}

const ORDER: readonly LookAnswer[] = ['problem', 'expected', 'unsure', 'false_alarm'];

/** The second look in one place: what it cleared, what still needs the owner, and why nothing happened when it
 * couldn't be taken. */
@Component({
  selector: 'sc-look-panel',
  imports: [SecondLook],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (shown()) {
      <section class="card">
        <h2>Second look</h2>
        <p class="sub">
          Claude read the code behind each security warning and said what it really does.
          @if (cost(); as c) {
            This one used about {{ c }} of Claude.
          }
        </p>
        @if (state()?.status === 'off') {
          <p>
            Not taken: LLM analysis is off in Settings, so every warning counts as the scanners gave
            it.
          </p>
        }
        @if (state()?.status === 'failed') {
          <p role="alert">
            It didn't work this time, so every warning without an answer still counts.
            {{ state()?.note }}
          </p>
        } @else if (state()?.note) {
          <p>{{ state()?.note }}</p>
        }
        @if (cleared().length; as n) {
          <p>
            <strong>{{ n }}</strong>
            {{ n === 1 ? 'warning was a false alarm' : 'warnings were false alarms' }} and
            {{ n === 1 ? "doesn't" : "don't" }} count. Each one is under All findings with its
            reason.
          </p>
        }
        @if (unowned().length; as n) {
          <div class="mine">
            <p>
              <strong>{{ n }}</strong>
              {{
                n === 1 ? 'warning looks like a false alarm' : 'warnings look like false alarms'
              }}, but skillcheck has no proof that you made this skill, so
              {{ n === 1 ? 'it still counts' : 'they still count' }}. Say you made it only if you
              did: a downloaded skill could be written to fool the second look.
            </p>
            <button class="btn small primary" [disabled]="busy()" (click)="mine()">
              I made this skill
            </button>
          </div>
        }
        @if (waiting().length) {
          <h3>Needs you ({{ waiting().length }})</h3>
          <ul>
            @for (w of waiting(); track w.ref.tool + w.ref.index) {
              <li>
                <p class="title sev-{{ w.finding.severity }}">
                  <i [style.background]="'var(--sev)'"></i>{{ w.finding.title }}
                  <span class="faint mono"
                    >{{ w.finding.file }}{{ w.finding.line ? ':' + w.finding.line : '' }}</span
                  >
                  <span class="faint">{{ w.display }}</span>
                </p>
                <sc-second-look
                  [checkId]="checkId()"
                  [finding]="w.finding"
                  [ref]="w.ref"
                  (changed)="changed.emit($event)"
                />
              </li>
            }
          </ul>
        }
      </section>
    }
  `,
  styles: `
    .mine {
      margin: 10px 0;
    }
    h3 {
      margin: 14px 0 4px;
    }
    ul {
      margin: 0;
      padding: 0;
      list-style: none;
    }
    li {
      padding: 10px 0;
      border-top: 1px solid var(--grid);
    }
    .title {
      margin: 0 0 4px;
      font-weight: 500;
      word-break: break-word;
    }
    .title i {
      display: inline-block;
      width: 10px;
      height: 10px;
      margin-right: 6px;
      border-radius: 2px;
    }
    .title span {
      margin-left: 8px;
      font-weight: 400;
      font-size: 12px;
    }
  `,
})
export class LookPanel {
  readonly result = input.required<SkillResult>();
  readonly checkId = input.required<string>();
  readonly changed = output<CheckReport>();

  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  protected readonly busy = signal(false);
  protected readonly state = computed(() => {
    const look = this.result().second_look;
    return look?.status ? look : null;
  });
  protected readonly cost = computed(() => {
    const usd = this.state()?.cost_usd;
    return usd ? `$${usd.toFixed(2)}` : '';
  });

  /** Every answered finding the owner hasn't settled. */
  private readonly looked = computed<readonly Row[]>(() =>
    this.result().runs.flatMap((r) =>
      r.findings
        .map((finding, index) => ({ finding, ref: { tool: r.tool, index }, display: r.display }))
        .filter((w) => w.finding.look?.answer && !w.finding.checked),
    ),
  );
  protected readonly cleared = computed(() => this.looked().filter((w) => w.finding.look?.cleared));
  protected readonly unowned = computed(() =>
    this.looked().filter((w) => w.finding.look?.held_by === 'owner'),
  );
  protected readonly waiting = computed(() => {
    const rank = (w: Row) => ORDER.indexOf(w.finding.look?.answer ?? 'unsure');
    return this.looked()
      .filter((w) => !w.finding.look?.cleared && w.finding.look?.held_by !== 'owner')
      .sort((a, b) => rank(a) - rank(b));
  });
  protected readonly shown = computed(() => !!this.state() || this.looked().length > 0);

  protected async mine(): Promise<void> {
    this.busy.set(true);
    try {
      this.changed.emit(
        await this.engine.call<CheckReport>('looks.mine', { check_id: this.checkId() }),
      );
    } catch (e) {
      this.notify.error('Could not save that you made this skill', e);
    } finally {
      this.busy.set(false);
    }
  }
}
