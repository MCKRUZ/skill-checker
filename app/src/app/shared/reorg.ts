import { ReorgChange } from '../core/models';
import { folderName } from './origin-tags';

/** The change Undo would reverse: the newest one still in effect (older ones wait until it is undone). */
export function undoable(changes: readonly ReorgChange[]): ReorgChange | null {
  const live = changes.filter((c) => !c.undone_at);
  return live.length ? live.reduce((a, b) => (Date.parse(b.at) > Date.parse(a.at) ? b : a)) : null;
}

/** "Retired", or "Moved into <project> by copy|link", marked when undone. */
export function changeSummary(c: ReorgChange): string {
  const what = c.action === 'retire' ? 'Retired' : `Moved into ${folderName(c.project)} by ${c.mode}`;
  return c.undone_at ? `${what} (undone)` : what;
}
