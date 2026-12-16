import { ChangeDetectionStrategy, Component, computed, inject, signal } from '@angular/core';
import { DomSanitizer, SafeHtml } from '@angular/platform-browser';
import { Engine } from '../../core/engine';
import { isDesktop } from '../../core/engine-transport';
import { InsightReportPage, InsightReports } from '../../core/insight-models';
import { Notifier } from '../../core/notifier';
import { reportAgeDays, reportDate } from './insight-words';

const STALE_DAYS = 30;

async function openInBrowser(path: string): Promise<void> {
  const { openPath } = await import('@tauri-apps/plugin-opener');
  await openPath(path);
}

/**
 * The report /insights in Claude Code wrote, shown where it was saved. skillcheck never runs /insights: a run uses
 * the plan's allowance, so only the person starts one.
 */
@Component({
  selector: 'sc-insights-page',
  templateUrl: './insights-page.html',
  styleUrl: './insights-page.scss',
  changeDetection: ChangeDetectionStrategy.OnPush,
})
export class InsightsPage {
  private readonly engine = inject(Engine);
  private readonly notify = inject(Notifier);
  private readonly sanitizer = inject(DomSanitizer);

  protected readonly list = signal<InsightReports | null>(null);
  protected readonly chosen = signal('');
  protected readonly page = signal<InsightReportPage | null>(null);
  protected readonly desktop = isDesktop();
  protected readonly reportDate = reportDate;
  /**
   * Trusted on purpose: the report is shown in a frame with an empty sandbox, so its scripts never run, it has no
   * origin of its own and cannot navigate, and the app's security policy still blocks anything it loads from the web.
   */
  protected readonly html = computed<SafeHtml | null>(() => {
    const p = this.page();
    return p ? this.sanitizer.bypassSecurityTrustHtml(p.html) : null;
  });
  protected readonly age = computed(() => {
    const newest = this.list()?.reports[0];
    return newest ? reportAgeDays(newest.at, new Date()) : 0;
  });
  protected readonly stale = computed(() => this.age() > STALE_DAYS);

  constructor() {
    void this.load();
  }

  private async load(): Promise<void> {
    try {
      const found = await this.engine.call<InsightReports>('insights.reports');
      this.list.set(found);
      if (found.reports.length) await this.pick(found.reports[0].file);
    } catch (e) {
      this.notify.error('Could not look for insights reports', e);
    }
  }

  protected async pick(file: string): Promise<void> {
    this.chosen.set(file);
    this.page.set(null);
    try {
      const page = await this.engine.call<InsightReportPage>('insights.report', { file });
      if (this.chosen() === file) this.page.set(page);
    } catch (e) {
      this.notify.error('Could not read that report', e);
    }
  }

  protected ageText(days: number): string {
    return days <= 0 ? 'today' : days === 1 ? 'yesterday' : `${days} days ago`;
  }

  protected async open(): Promise<void> {
    const p = this.page();
    if (!p) return;
    try {
      await openInBrowser(p.path);
    } catch (e) {
      this.notify.error('Could not open the report in your browser', e);
    }
  }
}
