import {
  ChangeDetectionStrategy,
  Component,
  computed,
  effect,
  inject,
  input,
  output,
  signal,
} from '@angular/core';
import { Engine } from '../../core/engine';
import { Notifier } from '../../core/notifier';
import { DayRange, ProjectTotal } from '../../core/token-models';
import { dollars, percent, projectName, rangeText, tokenCount, whenText } from './usage-words';

/** Projects side by side: what each cost at API prices in the window, largest first. */
@Component({
  selector: 'sc-usage-projects',
  template: `
    @if (rows(); as list) {
      @if (!list.length) {
        <div class="card empty">No project had a reply in {{ rangeText(days()) }}.</div>
      } @else {
        <section class="card">
          <div class="head">
            <h2>{{ list.length }} {{ list.length === 1 ? 'project' : 'projects' }}, by cost</h2>
            <span class="faint">{{ dollars(total()) }} in all</span>
          </div>
          <ul class="meters projects">
            @for (p of list; track p.project) {
              <li>
                <span class="label">
                  <span class="name">{{ projectName(p) }}</span>
                  <span class="folder faint" [title]="p.project">{{
                    p.project || 'Sessions with no folder'
                  }}</span>
                </span>
                <span class="track"
                  ><span class="fill" [style.width.%]="width(p.cost)"></span
                ></span>
                <span class="figure">{{ dollars(p.cost) }}</span>
                <span class="figure faint">{{ percent(p.cost, total()) }}</span>
                <span class="figure faint tokens">{{ tokenCount(p.tokens) }} tokens</span>
                <button type="button" class="btn small ghost" (click)="pick.emit(p.project)">
                  {{ p.sessions }} {{ p.sessions === 1 ? 'session' : 'sessions' }}
                </button>
                <span class="figure faint last">{{ whenText(p.last) }}</span>
              </li>
            }
          </ul>
        </section>
      }
    } @else {
      <div class="card empty">Totalling each project…</div>
    }
  `,
  styleUrls: ['./usage-common.scss', './usage-projects.scss'],
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class UsageProjects {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  readonly days = input.required<DayRange>();
  readonly revision = input(0);
  /** A project's sessions were asked for. */
  readonly pick = output<string>();

  protected readonly rows = signal<readonly ProjectTotal[] | null>(null);
  protected readonly total = computed(() =>
    (this.rows() ?? []).reduce((sum, p) => sum + p.cost, 0),
  );
  private readonly top = computed(() => Math.max(0, ...(this.rows() ?? []).map((p) => p.cost)));
  protected readonly dollars = dollars;
  protected readonly percent = percent;
  protected readonly projectName = projectName;
  protected readonly tokenCount = tokenCount;
  protected readonly whenText = whenText;
  protected readonly rangeText = rangeText;

  constructor() {
    effect(() => {
      const days = this.days();
      this.revision();
      void this.load(days);
    });
  }

  private async load(days: DayRange): Promise<void> {
    try {
      this.rows.set(await this.engine.call<ProjectTotal[]>('tokens.projects', { days }));
    } catch (e) {
      this.notify.error('Could not total each project', e);
    }
  }

  protected width(cost: number): number {
    return this.top() > 0 ? Math.max(0.5, (cost / this.top()) * 100) : 0;
  }
}
