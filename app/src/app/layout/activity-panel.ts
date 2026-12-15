import { ChangeDetectionStrategy, Component, computed, inject, output } from '@angular/core';
import { RouterLink } from '@angular/router';
import { ActivityStore } from '../core/activity.store';
import { SkillsStore } from '../core/skills.store';
import { AgoPipe } from '../shared/format';

/** Right-hand drawer: what is running now (with cancel) and a log of everything that happened. */
@Component({
  selector: 'sc-activity-panel',
  imports: [AgoPipe, RouterLink],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <header>
      <h2>Activity</h2>
      <button class="btn ghost small" (click)="closed.emit()" aria-label="Close activity">
        Close
      </button>
    </header>
    <section>
      <h3>Running now</h3>
      @for (job of activity.running(); track job.id) {
        <div class="job">
          <span class="spinner" aria-hidden="true"></span>
          <div class="grow">
            <div class="title">{{ job.title }}</div>
            @if (activity.checkFor(job.subject); as c) {
              <div class="bar">
                <div [style.width.%]="c.total ? (100 * c.done) / c.total : 0"></div>
              </div>
              <div class="faint small">{{ c.done }} of {{ c.total }} checkers finished</div>
            } @else if (job.progress.text) {
              <div class="faint small">{{ job.progress.text }}</div>
            }
          </div>
          <button class="btn small" (click)="activity.cancel(job.id)">Cancel</button>
        </div>
      } @empty {
        <p class="faint small">Nothing is running.</p>
      }
    </section>
    <section class="log">
      <h3>Log</h3>
      <ol>
        @for (line of activity.log(); track $index) {
          <li [class]="line.tone">
            <span class="when">{{ line.at | ago }}</span>
            @if (names()[line.subject]; as name) {
              <a [routerLink]="['/skills', line.subject]">{{ name }}</a>
            }
            <span>{{ line.text }}</span>
          </li>
        } @empty {
          <li class="faint">No activity yet.</li>
        }
      </ol>
    </section>
  `,
  styles: `
    :host {
      display: flex;
      flex-direction: column;
      height: 100%;
      background: var(--surface);
      border-left: 1px solid var(--ring);
      width: 360px;
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 14px 16px 10px;
    }
    section {
      padding: 4px 16px 12px;
    }
    h3 {
      font-size: 12px;
      color: var(--ink-2);
      font-weight: 500;
      text-transform: uppercase;
      letter-spacing: 0.04em;
      margin-bottom: 8px;
    }
    .job {
      display: flex;
      gap: 10px;
      align-items: flex-start;
      padding: 8px 0;
      border-bottom: 1px solid var(--grid);
    }
    .grow {
      flex: 1;
      min-width: 0;
    }
    .title {
      font-weight: 500;
    }
    .small {
      font-size: 12px;
    }
    .bar {
      height: 4px;
      background: var(--grid);
      border-radius: 2px;
      margin: 6px 0 4px;
      overflow: hidden;
    }
    .bar div {
      height: 100%;
      background: var(--accent);
      transition: width 0.3s;
    }
    .spinner {
      width: 14px;
      height: 14px;
      margin-top: 2px;
      border: 2px solid var(--grid);
      border-top-color: var(--accent);
      border-radius: 50%;
      animation: spin 0.8s linear infinite;
      flex: none;
    }
    @keyframes spin {
      to {
        transform: rotate(360deg);
      }
    }
    .log {
      flex: 1;
      min-height: 0;
      overflow-y: auto;
    }
    ol {
      list-style: none;
      margin: 0;
      padding: 0;
      font-size: 12.5px;
    }
    li {
      padding: 5px 0 5px 10px;
      border-left: 2px solid var(--grid);
      margin-bottom: 2px;
      display: flex;
      flex-wrap: wrap;
      gap: 0 6px;
    }
    li.good {
      border-left-color: var(--good);
    }
    li.warn {
      border-left-color: var(--warning);
    }
    li.bad {
      border-left-color: var(--critical);
    }
    .when {
      color: var(--ink-3);
      width: 100%;
      font-size: 12px;
    }
  `,
})
export class ActivityPanel {
  protected readonly activity = inject(ActivityStore);
  private readonly skills = inject(SkillsStore);
  readonly closed = output();
  protected readonly names = computed(() =>
    Object.fromEntries(this.skills.skills().map((s) => [s.id, s.name])),
  );
}
