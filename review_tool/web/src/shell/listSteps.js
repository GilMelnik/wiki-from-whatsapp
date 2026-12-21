// Where a keyboard step lands in a list (pure; ItemList uses it, tested in node).

/**
 * The position `step` (1: down, -1: up) moves to from `index` (-1: nothing chosen yet: the
 * first row it may land on) among `count` rows, passing over the rows `passes(position)` names;
 * "before" or "after" when no such row is left that way; -1 when there is none at all.
 */
export function steppedIndex(count, index, step, passes = () => false) {
  if (index === -1) {
    for (let at = 0; at < count; at += 1) if (!passes(at)) return at;
    return -1;
  }
  for (let at = index + step; at >= 0 && at < count; at += step) if (!passes(at)) return at;
  return step < 0 ? "before" : "after";
}
