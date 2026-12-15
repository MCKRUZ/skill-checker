import { describe, expect, it } from 'vitest';
import { placeBubble } from './info-tip';

const button = (left: number, top: number) => ({ left, right: left + 24, top, bottom: top + 24 });

describe('placeBubble', () => {
  it('should open under the button, lined up with its left edge', () => {
    expect(placeBubble(button(100, 50), 1280, 800)).toEqual({ left: 100, top: 80, bottom: null, width: 320 });
  });

  it('should slide left rather than run past the right edge, as for the last column', () => {
    expect(placeBubble(button(1200, 50), 1280, 800).left).toBe(1280 - 8 - 320);
  });

  it('should open above the button when there is little room under it', () => {
    expect(placeBubble(button(100, 700), 1280, 800)).toEqual({ left: 100, top: null, bottom: 106, width: 320 });
  });

  it('should narrow to fit a small window', () => {
    expect(placeBubble(button(10, 50), 300, 800).width).toBe(284);
  });
});
