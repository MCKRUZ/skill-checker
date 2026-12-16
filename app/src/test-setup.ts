// jsdom does no layout, so it has no scrollIntoView; every browser the app runs in does.
// The list pages call it when arrow keys move the selection.
if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = () => undefined;
}
