// A tool with a list and a chosen item shows them as two screens on a phone (see useNarrow): the
// list, and the chosen item with "‹ List" to go back. The screen is remembered per tool.

export const LIST_SCREEN = "list";
export const DETAIL_SCREEN = "detail";

/** The phone screen to show: the chosen item only when one is chosen. */
export function phoneScreen(screen, selectedKey) {
  return screen === DETAIL_SCREEN && selectedKey ? DETAIL_SCREEN : LIST_SCREEN;
}
