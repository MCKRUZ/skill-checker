import { Injectable, computed, inject, signal } from '@angular/core';
import { Engine } from './engine';
import { EngineEvent, JobView } from './models';

export interface LogLine {
  readonly at: Date;
  readonly job: string;
  readonly subject: string;
  readonly text: string;
  readonly tone: 'info' | 'good' | 'warn' | 'bad';
}

export interface ToolProgress {
  readonly tool: string;
  readonly display: string;
  readonly status: 'running' | 'ok' | 'skipped' | 'error';
  readonly findings: number;
  readonly reason: string;
  readonly duration: number;
}

/** Live view of a running check: which tools have started and finished. */
export interface CheckProgress {
  readonly job: string;
  readonly skillId: string;
  readonly total: number;
  readonly done: number;
  readonly tools: readonly ToolProgress[];
}

const MAX_LOG = 400;

/** Everything running or recently run: jobs, a human-readable activity log, and live check progress. */
@Injectable({ providedIn: 'root' })
export class ActivityStore {
  private readonly engine = inject(Engine);
  readonly jobs = signal<readonly JobView[]>([]);
  readonly log = signal<readonly LogLine[]>([]);
  readonly checks = signal<Readonly<Record<string, CheckProgress>>>({});
  readonly running = computed(() => this.jobs().filter((j) => j.status === 'running'));

  constructor() {
    this.engine.on((e) => this.apply(e));
    void this.engine.call<JobView[]>('jobs.list').then(
      (jobs) => this.seed(jobs),
      () => undefined,
    );
  }

  /** Live check progress for a skill, if a check is running on it. */
  checkFor(skillId: string): CheckProgress | undefined {
    return Object.values(this.checks()).find((c) => c.skillId === skillId);
  }

  jobFor(skillId: string): JobView | undefined {
    return this.running().find((j) => j.subject === skillId);
  }

  /** A running job that holds this skill but is busy with another one first (a workflow over many skills). */
  queuedIn(skillId: string): JobView | undefined {
    return this.running().find((j) => j.subject !== skillId && (j.claims ?? []).includes(skillId));
  }

  /** True while any running job holds the skill. */
  busy(skillId: string): boolean {
    return this.running().some((j) => j.subject === skillId || (j.claims ?? []).includes(skillId));
  }

  cancel(jobId: string): Promise<unknown> {
    return this.engine.call('jobs.cancel', { job_id: jobId });
  }

  /** Pick up jobs (and their check progress) that were already running when this window opened. */
  private seed(jobs: readonly JobView[]): void {
    this.jobs.set(jobs);
    const checks: Record<string, CheckProgress> = {};
    for (const j of jobs) {
      const c = j.progress.check;
      if (j.status === 'running' && c) {
        checks[j.id] = { job: j.id, skillId: j.subject, total: c.total, done: c.done, tools: c.tools };
      }
    }
    this.checks.update((live) => ({ ...checks, ...live }));
  }

  private apply(e: EngineEvent): void {
    const d = e.data as Record<string, unknown>;
    const job = String(d['job'] ?? '');
    const subject = String(d['subject'] ?? '');
    switch (e.event) {
      case 'job.started':
        this.upsertJob(d as unknown as JobView);
        this.add(job, subject, `${String(d['title'])} started`, 'info');
        break;
      case 'job.progress':
        // A workflow job moves from skill to skill, so its subject can change along with its text.
        this.jobs.update((all) =>
          all.map((j) => (j.id === job ? { ...j, subject, progress: { ...j.progress, ...d } } : j)),
        );
        this.add(job, subject, String(d['text'] ?? ''), 'info');
        break;
      case 'job.finished': {
        const view = d as unknown as JobView;
        this.upsertJob(view);
        const tone = view.status === 'done' ? 'good' : view.status === 'cancelled' ? 'warn' : 'bad';
        const tail = view.status === 'error' ? `: ${view.error}` : '';
        this.add(job, subject, `${view.title} ${view.status}${tail}`, tone);
        this.dropCheck(job);
        break;
      }
      case 'check.started':
        this.checks.update((all) => ({
          ...all,
          [job]: { job, skillId: subject, total: Number(d['total'] ?? 0), done: 0, tools: [] },
        }));
        break;
      case 'check.tool_started':
        this.patchTool(job, {
          tool: String(d['tool']),
          display: String(d['display']),
          status: 'running',
          findings: 0,
          reason: '',
          duration: 0,
        });
        break;
      case 'check.tool_done': {
        const status = d['status'] as ToolProgress['status'];
        this.patchTool(
          job,
          {
            tool: String(d['tool']),
            display: String(d['display']),
            status,
            findings: Number(d['findings'] ?? 0),
            reason: String(d['reason'] ?? ''),
            duration: Number(d['duration_s'] ?? 0),
          },
          Number(d['done'] ?? 0),
          { subject, total: Number(d['total'] ?? 0) },
        );
        if (status !== 'skipped') {
          const what =
            status === 'ok' ? `${String(d['findings'])} findings` : `error: ${String(d['reason'])}`;
          this.add(
            job,
            subject,
            `${String(d['display'])}: ${what}`,
            status === 'ok' ? 'info' : 'warn',
          );
        }
        break;
      }
      case 'check.skill_scored':
        // The job may go on (a workflow improves, then checks again), but this check is over.
        this.dropCheck(job);
        this.add(
          job,
          subject,
          `Verdict ${String(d['verdict'])}`,
          d['verdict'] === 'PASS' ? 'good' : 'warn',
        );
        break;
      case 'check.message':
        this.add(job, subject, String(d['text'] ?? ''), 'info');
        break;
    }
  }

  private upsertJob(view: JobView): void {
    this.jobs.update((all) => [view, ...all.filter((j) => j.id !== view.id)].slice(0, 100));
  }

  /** Record a tool's progress. If this window missed the check's start, the check is created from the
   * event itself (tool_done carries the subject and total). */
  private patchTool(
    job: string,
    tool: ToolProgress,
    done?: number,
    origin?: { readonly subject: string; readonly total: number },
  ): void {
    this.checks.update((all) => {
      const cur =
        all[job] ??
        (origin ? { job, skillId: origin.subject, total: origin.total, done: 0, tools: [] } : undefined);
      if (!cur) return all;
      const tools = [...cur.tools.filter((t) => t.tool !== tool.tool), tool];
      return { ...all, [job]: { ...cur, tools, done: done ?? cur.done } };
    });
  }

  private dropCheck(job: string): void {
    this.checks.update((all) => Object.fromEntries(Object.entries(all).filter(([k]) => k !== job)));
  }

  private add(job: string, subject: string, text: string, tone: LogLine['tone']): void {
    if (!text) return;
    this.log.update((lines) =>
      [{ at: new Date(), job, subject, text, tone }, ...lines].slice(0, MAX_LOG),
    );
  }
}
