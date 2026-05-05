export function orderChangedPartUids(
  changedUids: string[],
  preferredOrder: string[],
): string[] {
  const changed = new Set(changedUids);
  const ordered: string[] = [];

  for (const uid of preferredOrder) {
    if (!changed.has(uid) || ordered.includes(uid)) continue;
    ordered.push(uid);
  }

  for (const uid of changedUids) {
    if (ordered.includes(uid)) continue;
    ordered.push(uid);
  }

  return ordered;
}
