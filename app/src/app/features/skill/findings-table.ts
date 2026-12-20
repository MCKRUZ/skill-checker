import { ChangeDetectionStrategy, Component, computed, input, output, signal } from '@angular/core';
import { CheckReport, Finding, FindingRef, SEVERITIES, Severity, ToolRun } from '../../core/models';
import { FindingMark } from './finding-mark';
import { SecondLook } from './second-look';

interface Row extends Finding {
  readonly display: string;
  readonly key: string;
  readonly ref: FindingRef;
  /** Read and found harmless, by the owner or the second look. */
  readonly settled: boolean;
}

/** Every finding from every tool, filterable. Skill text is shown through interpolation only (escaped). */
@Component({
  selector: 'sc-findings-table',
  imports: [FindingMark, SecondLook],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <div class="filters">
      <input
        type="search"
        placeholder="Search findings"
        [value]="query()"
        (input)="query.set($any($event.target).value)"
        aria-label="Search findings"
      />
      <div class="sevs" role="group" aria-label="Severity">
        @for (s of severities; track s) {
          <button
            class="chip sev-{{ s }}"
            [class.on]="!hidden().has(s)"
            (click)="toggle(s)"
            [attr.aria-pressed]="!hidden().has(s)"
          >
            <span class="dot" [style.background]="'var(--sev)'"></span>{{ s }} {{ counts()[s] }}
          </button>
        }
      </div>
      <select [value]="tool()" (change)="tool.set($any($event.target).value)" aria-label="Tool">
        <option value="">All tools</option>
        @for (t of tools(); track t.tool) {
          <option [value]="t.tool">{{ t.display }}</option>
        }
      </select>
    </div>
    @if (rows().length) {
      <table class="data">
        <thead>
          <tr>
            <th>Severity</th>
            <th>Finding</th>
            <th>Tool</th>
            <th>Where</th>
          </tr>
        </thead>
        <tbody>
          @for (f of rows(); track f.key) {
            <tr
              class="click"
              [class.checked]="f.settled"
              (click)="open.set(open() === f.key ? '' : f.key)"
              [attr.aria-expanded]="open() === f.key"
            >
              <td class="sev-{{ f.severity }}">
                <span class="sev"><i [style.background]="'var(--sev)'"></i>{{ f.severity }}</span>
              </td>
              <td>
                {{ f.title }}
                @if (f.checked) {
                  <span class="tag">checked</span>
                } @else if (f.look?.cleared) {
                  <span class="tag">false alarm</span>
                }
                @if (open() === f.key) {
                  <div class="more">
                    @if (f.message && f.message !== f.title) {
                      <p>{{ f.message }}</p>
                    }
                    @if (f.evidence) {
                      <pre>{{ f.evidence }}</pre>
                    }
                    @if (f.remediation) {
                      <p><strong>Fix:</strong> {{ f.remediation }}</p>
                    }
                    @if (f.rule) {
                      <p class="faint mono">{{ f.rule }}</p>
                    }
                    <sc-second-look
                      [checkId]="checkId()"
                      [finding]="f"
                      [ref]="f.ref"
                      (changed)="changed.emit($event)"
                      (click)="$event.stopPropagation()"
                    />
                    @if (f.severity !== 'info' && !f.look?.cleared) {
                      <sc-finding-mark
                        [checkId]="checkId()"
                        [finding]="f"
                        [ref]="f.ref"
                        [alike]="alike()"
                        (changed)="changed.emit($event)"
                        (click)="$event.stopPropagation()"
                      />
                    }
                  </div>
                }
              </td>
              <td class="muted nowrap">{{ f.display }}</td>
              <td class="mono muted">{{ f.file }}{{ f.line ? ':' + f.line : '' }}</td>
            </tr>
          }
        </tbody>
      </table>
    } @else {
      <p class="empty">No findings match.</p>
    }
  `,
  styles: `
    .filters {
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      align-items: center;
      margin-bottom: 12px;
    }
    .filters input {
      flex: 1;
      min-width: 180px;
    }
    .sevs {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }
    .chip {
      cursor: pointer;
      background: none;
      font: inherit;
      font-size: 12px;
      opacity: 0.5;
    }
    .chip.on {
      opacity: 1;
      color: var(--ink);
    }
    .sev {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 12px;
      font-weight: 500;
      text-transform: capitalize;
    }
    .sev i {
      width: 10px;
      height: 10px;
      border-radius: 2px;
      display: inline-block;
    }
    tr.checked {
      opacity: 0.65;
    }
    .tag {
      margin-left: 6px;
      padding: 1px 7px;
      border-radius: 4px;
      font-size: 11.5px;
      background: var(--hover);
      color: var(--ink-2);
    }
    .nowrap {
      white-space: nowrap;
    }
    .more {
      margin-top: 6px;
      font-size: 12.5px;
      color: var(--ink-2);
    }
    .more p {
      margin: 4px 0;
    }
    pre {
      font-family: var(--mono);
      font-size: 12px;
      white-space: pre-wrap;
      word-break: break-word;
      background: var(--hover);
      padding: 8px;
      border-radius: 4px;
      margin: 6px 0;
    }
  `,
})
export class FindingsTable {
  readonly runs = input.required<readonly ToolRun[]>();
  readonly checkId = input.required<string>();
  readonly changed = output<CheckReport>();
  protected readonly severities = SEVERITIES;
  protected readonly query = signal('');
  protected readonly tool = signal('');
  protected readonly hidden = signal<ReadonlySet<Severity>>(new Set<Severity>(['info']));
  protected readonly open = signal('');

  protected readonly all = computed<readonly Row[]>(() =>
    this.runs().flatMap((r) =>
      r.findings.map((f, i) => ({
        ...f,
        display: r.display,
        key: `${r.tool}-${i}`,
        ref: { tool: r.tool, index: i },
        settled: !!f.checked || !!f.look?.cleared,
      })),
    ),
  );
  protected readonly tools = computed(() => this.runs().filter((r) => r.findings.length));
  protected readonly counts = computed(() => {
    const c: Record<string, number> = Object.fromEntries(SEVERITIES.map((s) => [s, 0]));
    this.all().forEach((f) => (c[f.severity] += 1));
    return c;
  });
  /** The open finding's twins elsewhere in the skill: one reading often settles them all. */
  protected readonly alike = computed(() => {
    const one = this.all().find((f) => f.key === this.open());
    if (!one?.rule) return [];
    return this.all()
      .filter((f) => f.key !== one.key && !f.settled && f.tool === one.tool)
      .filter((f) => f.rule === one.rule && f.severity === one.severity)
      .map((f) => ({ ref: f.ref, where: `${f.file}${f.line ? ':' + f.line : ''}` }));
  });
  protected readonly rows = computed(() => {
    const q = this.query().trim().toLowerCase();
    const rank = (s: Severity) => SEVERITIES.indexOf(s);
    return this.all()
      .filter((f) => !this.hidden().has(f.severity))
      .filter((f) => !this.tool() || f.tool === this.tool())
      .filter(
        (f) => !q || `${f.title} ${f.message} ${f.file} ${f.display}`.toLowerCase().includes(q),
      )
      .sort((a, b) => +a.settled - +b.settled || rank(a.severity) - rank(b.severity));
  });

  protected toggle(s: Severity): void {
    this.hidden.update((h) => {
      const next = new Set(h);
      if (next.has(s)) next.delete(s);
      else next.add(s);
      return next;
    });
  }
}
