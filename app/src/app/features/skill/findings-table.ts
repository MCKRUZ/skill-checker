import { ChangeDetectionStrategy, Component, computed, input, output, signal } from '@angular/core';
import { CheckReport, Finding, FindingRef, SEVERITIES, Severity, ToolRun } from '../../core/models';
import { GridColumn } from '../../shared/data-grid/grid-model';
import { FilterButton } from '../../shared/filters/filter-button';
import { FilterChips } from '../../shared/filters/filter-chips';
import { ColumnFilter, Filters } from '../../shared/filters/filter-model';
import { FilterState } from '../../shared/filters/filter-state';
import { capital } from '../../shared/format';
import { FindingMark } from './finding-mark';
import { SecondLook } from './second-look';

interface Row extends Finding {
  readonly display: string;
  readonly key: string;
  readonly ref: FindingRef;
  /** Read and found harmless, by the owner or the second look. */
  readonly settled: boolean;
}

const where = (f: Finding) => f.file + (f.line ? `:${f.line}` : '');

const COLUMNS: readonly GridColumn<Row>[] = [
  {
    id: 'severity',
    header: 'Severity',
    value: (f) => SEVERITIES.indexOf(f.severity),
    text: (f) => capital(f.severity),
    filter: 'choice',
  },
  { id: 'finding', header: 'Finding', value: (f) => f.title, filter: 'text' },
  { id: 'tool', header: 'Tool', value: (f) => f.display, filter: 'choice' },
  { id: 'where', header: 'Where', value: where, filter: 'text' },
];

const only = (picked: readonly Severity[]): ColumnFilter => ({
  kind: 'choice',
  picked: picked.map(capital),
});

/** Every finding from every tool, filterable. Skill text is shown through interpolation only (escaped). */
@Component({
  selector: 'sc-findings-table',
  imports: [FindingMark, SecondLook, FilterButton, FilterChips],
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
            [class.on]="showing(s)"
            (click)="toggle(s)"
            [attr.aria-pressed]="showing(s)"
          >
            <span class="dot" [style.background]="'var(--sev)'"></span>{{ s }} {{ counts()[s] }}
          </button>
        }
      </div>
    </div>
    <sc-filter-chips class="above" [filters]="filters" />
    @if (filters.kept().length) {
      <table class="data">
        <thead>
          <tr>
            <th>Severity <sc-filter-button [filters]="filters" column="severity" /></th>
            <th>Finding <sc-filter-button [filters]="filters" column="finding" /></th>
            <th>Tool <sc-filter-button [filters]="filters" column="tool" /></th>
            <th>Where <sc-filter-button [filters]="filters" column="where" /></th>
          </tr>
        </thead>
        <tbody>
          @for (f of filters.kept(); track f.key) {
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
              <td class="mono muted">{{ where(f) }}</td>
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
  protected readonly where = where;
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
      .map((f) => ({ ref: f.ref, where: where(f) }));
  });
  protected readonly rows = computed(() => {
    const q = this.query().trim().toLowerCase();
    const rank = (s: Severity) => SEVERITIES.indexOf(s);
    return this.all()
      .filter(
        (f) => !q || `${f.title} ${f.message} ${f.file} ${f.display}`.toLowerCase().includes(q),
      )
      .sort((a, b) => +a.settled - +b.settled || rank(a.severity) - rank(b.severity));
  });

  protected readonly filters = new FilterState(
    () => COLUMNS,
    () => this.rows(),
    () => this.checkId(),
    // Notes that are only for information start hidden, and the chip above says so.
    (): Filters =>
      this.counts()['info'] ? { severity: only(SEVERITIES.filter((s) => s !== 'info')) } : {},
  );

  protected showing(s: Severity): boolean {
    const f = this.filters.get('severity');
    return f?.kind !== 'choice' || f.picked.includes(capital(s));
  }

  protected toggle(s: Severity): void {
    const picked = SEVERITIES.filter((x) => (x === s ? !this.showing(x) : this.showing(x)));
    // The last one stays on: with none picked there is no filter, and every severity would come back.
    if (!picked.length) return;
    this.filters.set('severity', picked.length === SEVERITIES.length ? null : only(picked));
  }
}
