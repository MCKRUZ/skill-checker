import { Directive, inject } from '@angular/core';
import { isDesktop } from '../core/engine-transport';
import { Notifier } from '../core/notifier';

const WEB = /^https?:\/\//i;

/**
 * A click on a link to the web. In the desktop app the webview would open nothing (or the page in place of the
 * app), so the link goes to the system browser through Tauri's opener plugin; only http and https are ever passed
 * on. In a plain browser the link's own target="_blank" does the work.
 */
export async function openOutside(
  event: MouseEvent,
  desktop: boolean,
  open: (url: string) => Promise<void>,
): Promise<void> {
  if (!desktop) return;
  event.preventDefault();
  const href = (event.currentTarget as HTMLAnchorElement).href;
  if (WEB.test(href)) await open(href);
}

async function systemBrowser(url: string): Promise<void> {
  const { openUrl } = await import('@tauri-apps/plugin-opener');
  await openUrl(url);
}

/** Put on every link that leaves the app: `<a scExternal [href]="url">`. */
@Directive({
  selector: 'a[scExternal]',
  host: { target: '_blank', rel: 'noopener noreferrer', '(click)': 'open($event)' },
})
export class ExternalLink {
  private readonly notify = inject(Notifier);

  protected async open(event: MouseEvent): Promise<void> {
    try {
      await openOutside(event, isDesktop(), systemBrowser);
    } catch (e) {
      this.notify.error('Could not open the link', e);
    }
  }
}
