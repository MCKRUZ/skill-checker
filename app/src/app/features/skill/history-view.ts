import { ChangeDetectionStrategy, Component, computed, input } from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { SkillDetail } from '../../core/models';
import { AgoPipe, OutcomePipe, dollars } from '../../shared/format';
import { VerdictBadge } from '../../shared/verdict-badge';

/** What happened to a skill over time: workflow runs step by step, and every maker run with its cost. */
@Component({
  selector: 'sc-history-view',
  imports: [AgoPipe, OutcomePipe, VerdictBadge, DecimalPipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @let s = skill();
    <section class="card">
      <h3>Workflow runs</h3>
      @for (p of s.pipelines; track p.id) {
        <div class="run">
          <div class="head">
            <strong>{{ p.status | outcome }}</strong>
            <span class="faint">{{ p.started_at | ago }}</span>
          </div>
          <ol class="steps">
            @for (step of p.steps; track $index) {
              <li>
                @switch (step.kind) {
                  @case ('check') {
                    <span>Checked {{ label(step.version_id) }}</span>
                    <sc-verdict [verdict]="step.verdict" />
                    @if (step.score != null) {
                      <span class="faint">score {{ step.score | number: '1.0-0' }}</span>
                    }
                  }
                  @case ('improve') {
                    <span>
                      Improved {{ label(step.version_id) }}
                      @if (step.to_version_id) {
                        → {{ label(step.to_version_id) }}
                      } @else {
                        ({{ step.status === 'no_change' ? 'no change' : step.status }})
                      }
                    </span>
                    <span class="faint">{{ cost(step.cost_usd) }}</span>
                  }
                  @case ('install') {
                    <span>Installed {{ label(step.version_id) }} to {{ step.target_path }}</span>
                  }
                  @default {
                    <span class="bad">{{ step.error }}</span>
                  }
                }
              </li>
            }
          </ol>
        </div>
      } @empty {
        <p class="faint">
          No workflow runs yet. "Run workflow" checks the skill and improves it until it passes.
        </p>
      }
    </section>

    <section class="card">
      <h3>Maker runs</h3>
      @if (s.makes.length) {
        <table class="data">
          <thead>
            <tr>
              <th>When</th>
              <th>Maker</th>
              <th>Result</th>
              <th>Cost</th>
              <th>What it did</th>
            </tr>
          </thead>
          <tbody>
            @for (m of s.makes; track m.id) {
              <tr>
                <td class="muted">{{ m.started_at | ago }}</td>
                <td>{{ m.maker }}</td>
                <td>
                  @if (m.to_version_id) {
                    {{ label(m.from_version_id) }} → {{ label(m.to_version_id) }}
                  } @else {
                    {{ m.status === 'no_change' ? 'no change' : m.status }}
                  }
                </td>
                <td class="muted">{{ cost(m.cost_usd) }}</td>
                <td class="summary">{{ m.error || m.summary }}</td>
              </tr>
            }
          </tbody>
        </table>
      } @else {
        <p class="faint">No maker has worked on this skill yet.</p>
      }
    </section>
  `,
  styles: `
    :host {
      display: grid;
      gap: 16px;
    }
    h3 {
      margin: 0 0 10px;
      font-size: 14px;
    }
    .run + .run {
      border-top: 1px solid var(--grid);
      margin-top: 12px;
      padding-top: 12px;
    }
    .head {
      display: flex;
      gap: 10px;
      align-items: baseline;
    }
    .steps {
      margin: 8px 0 0;
      padding-left: 20px;
      display: grid;
      gap: 6px;
    }
    .steps li span + * {
      margin-left: 8px;
    }
    .summary {
      white-space: pre-wrap;
      font-size: 12.5px;
      max-width: 520px;
    }
    .bad {
      color: var(--critical-ink);
    }
  `,
})
export class HistoryView {
  readonly skill = input.required<SkillDetail>();
  private readonly numbers = computed(
    () => new Map(this.skill().versions.map((v) => [v.id, v.number] as const)),
  );

  protected label(versionId: string | null | undefined): string {
    const n = versionId ? this.numbers().get(versionId) : undefined;
    return n ? `v${n}` : 'a version';
  }

  protected cost(value: number | null | undefined): string {
    return dollars(value);
  }
}
