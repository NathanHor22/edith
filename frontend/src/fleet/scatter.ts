import type { Group } from "../dashboard/session";

type Point = { x: number; y: number };
type Card = Point & { text: string; slot: number; tilt: number; tint: number };
type Table = { groups: Group[]; cards: Card[]; next: number; compact: boolean };

// Percentage centres leave room for the rotated corners and the controls.
// Fill the gaps between the first three cards before covering any of them.
const wide = [
  [48, 48, -3], [17, 28, -10], [81, 72, 8], [57, 16, 5],
  [23, 77, 6], [84, 32, -6], [52, 84, -5],
];
const narrow = [
  [26, 47, -4], [74, 22, 5], [72, 82, -5],
  [26, 16, -6], [26, 79, 4], [75, 53, -3],
];

// Each stream frame is a complete list, newest first. Preserve the position of
// repeats, the card under the pointer and at most two real cards per spot.
export function deal(groups: Group[], compact: boolean, old?: Table, held?: string): Table {
  const spots = compact ? narrow : wide;
  const previous = old?.compact === compact ? old : undefined;
  const all = new Set(groups.map(group => group.text));
  const cards = previous?.cards.filter(card => all.has(card.text)) ?? [];
  // On a phone a single full-size card has its own reading space. Make room
  // for the second card without disturbing a drag already in progress.
  if (compact && cards.length === 1 && groups.length > 1 && cards[0].text !== held) {
    cards[0] = { ...cards[0], x: narrow[0][0] };
  }
  let next = previous?.next ?? 0;
  const front = groups.slice(0, spots.length).map(group => group.text);
  if (held && !front.includes(held) && cards.some(card => card.text === held)) front.pop();
  const reserved = cards.filter(card => front.includes(card.text) || card.text === held);
  for (const text of front.reverse()) {
    if (reserved.some(card => card.text === text)) continue;
    // A dragged note can straddle two spots. Prefer the widest clear area,
    // breaking ties by the authored order. Never deal over the held note.
    let best = -Infinity, slot = 0;
    spots.forEach(([x, y], i) => {
      let score = 1;
      for (const card of reserved) {
        const gap = Math.max(Math.abs(x - card.x) / (compact ? 44 : 26), Math.abs(y - card.y) / 28);
        score = Math.min(score, gap - (card.text === held && gap < 1 ? 2 : 0));
      }
      if (score > best) { best = score; slot = i; }
    });
    const [x, y, angle] = spots[slot];
    const turn = Math.floor(next / spots.length) % 3;
    const tilt = turn === 0 ? angle : turn === 1 ? -angle * .85 : angle * .55;
    const card = { text, slot, x: compact && groups.length === 1 ? 50 : x, y, tilt, tint: next++ % 5 };
    cards.push(card);
    reserved.push(card);
  }
  const order = new Map(groups.map(({ text }, i) => [text, i]));
  const depth = spots.map(() => 0);
  cards.sort((a, b) => order.get(a.text)! - order.get(b.text)!);
  return { groups, compact, next, cards: cards.filter(card => ++depth[card.slot] <= 2 || card.text === held) };
}
