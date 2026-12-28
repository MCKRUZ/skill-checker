/** Working a column's filter in a page's specs, the way a person does. */
type Settle = () => Promise<unknown>;

/** Presses a column's filter button (or its chip, when it has no header on screen) and gives the popover. */
export async function openFilter(
  root: HTMLElement,
  id: string,
  settle: Settle,
): Promise<HTMLElement> {
  const button = root.querySelector<HTMLElement>(`[data-filter="${id}"]`);
  if (!button) throw new Error(`No filter button for "${id}"`);
  button.click();
  await settle();
  return root.querySelector<HTMLElement>('sc-filter-editor .editor')!;
}

export async function typeIn(box: Element, value: string, settle: Settle): Promise<void> {
  (box as HTMLInputElement).value = value;
  box.dispatchEvent(new Event('input'));
  await settle();
}

/** Keeps the rows whose column contains some words. */
export async function filterText(
  root: HTMLElement,
  id: string,
  words: string,
  settle: Settle,
): Promise<void> {
  const editor = await openFilter(root, id, settle);
  await typeIn(editor.querySelector('input')!, words, settle);
}

/** Presses a one-click range or time, or ticks a value, by its words. */
export async function pickFilter(
  root: HTMLElement,
  id: string,
  words: string,
  settle: Settle,
): Promise<void> {
  const editor = await openFilter(root, id, settle);
  const said = (e: Element) => e.textContent!.replace(/\s+/g, ' ').trim();
  const value = [...editor.querySelectorAll('.value')].find((v) => said(v) === words);
  const target =
    value?.parentElement?.querySelector<HTMLElement>('input') ??
    [...editor.querySelectorAll<HTMLElement>('.ranges button')].find((b) => said(b) === words);
  if (!target) throw new Error(`"${words}" isn't offered for "${id}"`);
  target.click();
  await settle();
}
