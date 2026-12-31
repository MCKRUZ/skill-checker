import { ChangeDetectionStrategy, Component, computed, inject, input } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ActivityStore } from '../../core/activity.store';
import { SkillSummary } from '../../core/models';
import { SkillsStore } from '../../core/skills.store';
import { cardMark } from '../../shared/decision-words';
import { AgoPipe, OutcomePipe, originLabel } from '../../shared/format';
import { originTags } from '../../shared/origin-tags';
import { switchTag } from '../../shared/switches';
import { usageLine } from '../../shared/usage';
import { ScoreMeter } from '../../shared/score-meter';
import { VerdictBadge } from '../../shared/verdict-badge';

@Component({
  selector: 'sc-skill-card',
  imports: [RouterLink, VerdictBadge, ScoreMeter, AgoPipe, OutcomePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let s = skill();
    <a class="card" [routerLink]="['/skills', s.id]" [attr.aria-label]="'Open ' + s.name">
      <div class="top">
        <span class="name">{{ s.name }}</span>
        <span class="ver faint">v{{ s.latest_version?.number }}</span>
      </div>
      @let t = tags();
      <div
        class="tags"
        [title]="
          origin() +
          '
' +
          s.origin_ref
        "
      >
        @if (t.where) {
          <span class="tag where" [class.project]="t.whereKey !== 'global'">{{ t.where }}</span>
        }
        <span class="tag">{{ t.from }}</span>
        @if (off()) {
          <span class="tag back" title="Claude Code's switch for this skill">{{ off() }}</span>
        }
        @if (s.returned) {
          <span class="tag back" title="Set aside, but back in your skills folder"
            >Back in skills folder</span
          >
        }
      </div>
      @if (use()) {
        <div class="use faint" [class.idle]="!s.usage">{{ use() }}</div>
      }
      @if (s.description) {
        <p class="desc muted">{{ s.description }}</p>
      }
      @if (progress(); as p) {
        <div class="live">
          <div class="bar">
            <div [style.width.%]="p.total ? (100 * p.done) / p.total : 0"></div>
          </div>
          <span class="faint">{{ p.done }}/{{ p.total }} checkers · {{ runningNames() }}</span>
        </div>
      } @else if (job(); as j) {
        <div class="live">
          <span class="faint">{{ j.progress.text || j.title }}</span>
        </div>
      } @else if (queued()) {
        <div class="live">
          <span class="faint">Queued in the workflow run</span>
        </div>
      } @else {
        <div class="foot">
          <sc-verdict [verdict]="s.latest_check?.verdict" />
          @if (s.latest_check; as c) {
            <div class="scores">
              <sc-score label="Security" [value]="c.scores.security" [compact]="true" />
              <sc-score label="Quality" [value]="c.scores.quality" [compact]="true" />
            </div>
          } @else {
            <span class="faint when">added {{ s.created_at | ago }}</span>
          }
        </div>
        @if (mark(); as text) {
          <div class="mark">
            <span class="chip" [class]="s.improve.state">{{ text }}</span>
          </div>
        } @else if (s.latest_pipeline; as pl) {
          <div class="outcome faint">{{ pl.status | outcome }}</div>
        }
      }
    </a>
    @if (!busy() && (s.stage === 'imported' || s.stage === 'needs_review')) {
      <button class="btn small quick" (click)="check($event)">Check now</button>
    }
  `,
  styles: `
    :host {
      display: block;
      position: relative;
    }
    .card {
      display: block;
      padding: 12px 13px;
      color: inherit;
      text-decoration: none;
      transition:
        border-color 0.12s,
        box-shadow 0.12s;
    }
    .card:hover {
      border-color: var(--axis);
      box-shadow: var(--shadow);
      text-decoration: none;
    }
    .top {
      display: flex;
      align-items: baseline;
      gap: 8px;
    }
    .name {
      font-weight: 600;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      flex: 1;
    }
    .ver {
      font-size: 12px;
      font-variant-numeric: tabular-nums;
    }
    .tags {
      display: flex;
      flex-wrap: wrap;
      gap: 4px;
      margin-top: 4px;
    }
    .tag.back {
      color: var(--critical-ink);
    }
    .use {
      margin-top: 5px;
      font-size: 12px;
    }
    .use.idle {
      font-style: italic;
    }
    .tag {
      font-size: 12px;
      line-height: 1.5;
      padding: 0 6px;
      border-radius: var(--radius-sm);
      background: var(--hover);
      color: var(--ink-2);
      max-width: 100%;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .tag.where {
      background: var(--accent-soft);
      /* Faint text inside the blue tint uses the secondary grey: the faint one is under 4.5:1 on it. */
      --ink-3: var(--ink-2);
      color: var(--accent);
    }
    .tag.where.project {
      background: var(--press);
      color: var(--ink);
    }
    .desc {
      margin: 8px 0 0;
      font-size: 12.5px;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }
    .foot {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px 12px;
      margin-top: 10px;
      min-height: 30px;
    }
    .scores {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(90px, 1fr));
      gap: 6px 10px;
      flex: 1 1 100px;
      min-width: 0;
    }
    .when {
      font-size: 12px;
    }
    .live {
      margin-top: 10px;
      font-size: 12px;
    }
    .bar {
      height: 4px;
      background: var(--grid);
      border-radius: 2px;
      margin-bottom: 5px;
      overflow: hidden;
    }
    .bar div {
      height: 100%;
      background: var(--accent);
      transition: width 0.3s;
    }
    .quick {
      position: absolute;
      top: 9px;
      right: 9px;
      opacity: 0;
      transition: opacity 0.12s;
    }
    .mark {
      margin-top: 8px;
    }
    .mark .chip {
      white-space: normal;
      border-radius: 10px;
    }
    .chip.waiting {
      border-color: var(--accent);
      color: var(--ink);
    }
    .outcome {
      font-size: 12px;
      margin-top: 6px;
    }
    :host:hover .quick,
    .quick:focus-visible {
      opacity: 1;
    }
  `,
})
export class SkillCard {
  readonly skill = input.required<SkillSummary>();
  private readonly activity = inject(ActivityStore);
  private readonly store = inject(SkillsStore);
  protected readonly mark = computed(() => cardMark(this.skill().improve));
  protected readonly origin = computed(() => originLabel(this.skill().origin));
  protected readonly tags = computed(() => originTags(this.skill().origin));
  protected readonly off = computed(() => switchTag(this.skill().switch));
  protected readonly use = computed(() => usageLine(this.skill().usage, this.store.usageRead()));
  protected readonly progress = computed(() => this.activity.checkFor(this.skill().id));
  protected readonly job = computed(() => this.activity.jobFor(this.skill().id));
  protected readonly queued = computed(() => !!this.activity.queuedIn(this.skill().id));
  protected readonly busy = computed(() => this.activity.busy(this.skill().id));
  protected readonly runningNames = computed(() => {
    const names = (this.progress()?.tools ?? [])
      .filter((t) => t.status === 'running')
      .map((t) => t.display);
    return names.length
      ? names.slice(0, 2).join(', ') + (names.length > 2 ? ` +${names.length - 2}` : '')
      : 'finishing';
  });

  protected check(e: Event): void {
    e.preventDefault();
    void this.store.check(this.skill().id);
  }
}
