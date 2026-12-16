import { Engine } from '../../core/engine';
import { isDesktop } from '../../core/engine-transport';

/**
 * Saves a table as a CSV file. In the app the system's save dialog asks where and the engine writes it;
 * in a browser it downloads. Returns where it went, or null when the person cancelled.
 */
export async function saveCsv(engine: Engine, name: string, text: string): Promise<string | null> {
  const file = `${name}.csv`;
  if (!isDesktop()) {
    // The byte order mark tells Excel the file is UTF-8, so accents and dashes read right.
    const url = URL.createObjectURL(new Blob(['﻿', text], { type: 'text/csv;charset=utf-8' }));
    const a = Object.assign(document.createElement('a'), { href: url, download: file });
    a.click();
    URL.revokeObjectURL(url);
    return file;
  }
  const { save } = await import('@tauri-apps/plugin-dialog');
  const path = await save({
    title: 'Export the table',
    defaultPath: file,
    filters: [{ name: 'CSV (opens in Excel)', extensions: ['csv'] }],
  });
  if (!path) return null;
  await engine.call('files.save_csv', { path, text });
  return path;
}
