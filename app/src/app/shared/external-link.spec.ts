import { openOutside } from './external-link';

function click(href: string): { event: MouseEvent; prevented: () => boolean } {
  const a = document.createElement('a');
  a.href = href;
  const event = new MouseEvent('click', { cancelable: true });
  Object.defineProperty(event, 'currentTarget', { value: a });
  return { event, prevented: () => event.defaultPrevented };
}

describe('openOutside', () => {
  it('should hand a web link to the system browser inside the desktop app, not the app window', async () => {
    const opened: string[] = [];
    const c = click('https://example.com/docs');
    await openOutside(c.event, true, async (url) => {
      opened.push(url);
    });
    expect(opened).toEqual(['https://example.com/docs']);
    expect(c.prevented()).toBe(true);
  });

  it('should leave the link to the browser when not in the desktop app', async () => {
    const opened: string[] = [];
    const c = click('https://example.com/');
    await openOutside(c.event, false, async (url) => {
      opened.push(url);
    });
    expect(opened).toEqual([]);
    expect(c.prevented()).toBe(false);
  });

  it('should never hand anything but a web link to the opener', async () => {
    const opened: string[] = [];
    const c = click('file:///C:/Windows/notepad.exe');
    await openOutside(c.event, true, async (url) => {
      opened.push(url);
    });
    expect(opened).toEqual([]);
    expect(c.prevented()).toBe(true);
  });

  it('should report a link the system could not open', async () => {
    const c = click('https://example.com/');
    await expect(
      openOutside(c.event, true, async () => {
        throw new Error('no browser');
      }),
    ).rejects.toThrow('no browser');
  });
});
