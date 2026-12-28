export type LocalWishlistEntry = { wishlistId: string };

export type LocalWishlistConflict<T extends LocalWishlistEntry> = {
  id: string;
  wishlistId: string;
  base: T | null;
  proposed: T | null;
  current: T | null;
};

export type LocalWishlistDocument<T extends LocalWishlistEntry> = {
  version: 1;
  revision: number;
  legacySnapshot: string | null;
  items: T[];
  conflicts: LocalWishlistConflict<T>[];
};

export type LocalWishlistChange<T extends LocalWishlistEntry> = {
  wishlistId: string;
  base: T | null;
  proposed: T | null;
};

type ChangeResult = 'applied' | 'conflict' | 'changed';

function sameValue(a: unknown, b: unknown) {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function createLocalWishlistStore<T extends LocalWishlistEntry>(
  legacyKey: string,
  validateItems: (value: unknown) => T[],
) {
  const key = `${legacyKey}-coordinated-v1`;
  const lockName = `${key}-lock`;
  let latestRevision = -1;

  function parseItems(raw: string | null) {
    return raw === null ? [] : validateItems(JSON.parse(raw));
  }

  function parseDocument(raw: string): LocalWishlistDocument<T> {
    const value: unknown = JSON.parse(raw);
    if (!value || typeof value !== 'object' || !('version' in value) || value.version !== 1
      || !('revision' in value) || !Number.isSafeInteger(value.revision) || typeof value.revision !== 'number'
      || value.revision < 0 || !('legacySnapshot' in value)
      || (value.legacySnapshot !== null && typeof value.legacySnapshot !== 'string')
      || !('items' in value) || !('conflicts' in value) || !Array.isArray(value.conflicts)) {
      throw new Error('Invalid coordinated wish list.');
    }
    const items = validateItems(value.items);
    parseItems(value.legacySnapshot);
    const conflictIds = new Set<string>();
    const conflicts: LocalWishlistConflict<T>[] = value.conflicts.map((conflict: unknown) => {
      if (!conflict || typeof conflict !== 'object' || !('id' in conflict) || typeof conflict.id !== 'string'
        || !conflict.id || conflictIds.has(conflict.id) || !('wishlistId' in conflict)
        || typeof conflict.wishlistId !== 'string' || !conflict.wishlistId
        || !('base' in conflict) || !('proposed' in conflict) || !('current' in conflict)) {
        throw new Error('Invalid coordinated wish-list conflict.');
      }
      const readItem = (item: unknown) => {
        if (item === null) return null;
        const [parsed] = validateItems([item]);
        if (parsed.wishlistId !== conflict.wishlistId) throw new Error('Invalid wish-list conflict item.');
        return parsed;
      };
      conflictIds.add(conflict.id);
      return {
        id: conflict.id, wishlistId: conflict.wishlistId,
        base: readItem(conflict.base), proposed: readItem(conflict.proposed), current: readItem(conflict.current),
      };
    });
    return { version: 1, revision: value.revision, legacySnapshot: value.legacySnapshot, items, conflicts };
  }

  function replaceItem(items: T[], id: string, item: T | null) {
    const remaining = items.filter((entry) => entry.wishlistId !== id);
    return item === null ? remaining : [item, ...remaining];
  }

  function addConflict(document: LocalWishlistDocument<T>, change: LocalWishlistChange<T>, current: T | null) {
    if (!globalThis.crypto?.randomUUID) throw new Error('Secure conflict identifiers are unavailable.');
    document.conflicts.push({ id: crypto.randomUUID(), ...change, current });
  }

  function applyChange(
    document: LocalWishlistDocument<T>, change: LocalWishlistChange<T>, retainChanged: boolean,
  ): ChangeResult {
    if (!change.wishlistId || (change.base && change.base.wishlistId !== change.wishlistId)
      || (change.proposed && change.proposed.wishlistId !== change.wishlistId)) {
      throw new Error('Invalid wish-list change.');
    }
    const current = document.items.find((item) => item.wishlistId === change.wishlistId) ?? null;
    if (sameValue(current, change.proposed)) return 'applied';
    if (!sameValue(current, change.base)) {
      if (retainChanged) return 'changed';
      addConflict(document, change, current);
      return 'conflict';
    }
    document.items = replaceItem(document.items, change.wishlistId, change.proposed);
    return 'applied';
  }

  function reconcileLegacy(document: LocalWishlistDocument<T>, legacy: string | null) {
    if (legacy === document.legacySnapshot) return false;
    const previous = parseItems(document.legacySnapshot);
    const next = parseItems(legacy);
    const before = new Map(previous.map((item) => [item.wishlistId, item]));
    const after = new Map(next.map((item) => [item.wishlistId, item]));
    for (const id of new Set([...before.keys(), ...after.keys()])) {
      const base = before.get(id) ?? null;
      const proposed = after.get(id) ?? null;
      if (!sameValue(base, proposed)) applyChange(document, { wishlistId: id, base, proposed }, false);
    }
    document.legacySnapshot = legacy;
    return true;
  }

  async function locked<R>(
    operation: (document: LocalWishlistDocument<T>) => { result: R; changed: boolean },
  ): Promise<{ document: LocalWishlistDocument<T>; result: R }> {
    if (!navigator.locks) throw new Error('Cross-tab locking is unavailable in this browser.');
    return navigator.locks.request(lockName, () => {
      const stored = localStorage.getItem(key);
      const legacy = localStorage.getItem(legacyKey);
      if (stored === null && latestRevision >= 0) {
        throw new Error('The coordinated wish list disappeared from browser storage.');
      }
      const document: LocalWishlistDocument<T> = stored === null
        ? { version: 1, revision: 0, legacySnapshot: legacy, items: parseItems(legacy), conflicts: [] }
        : parseDocument(stored);
      if (stored !== null && document.revision < latestRevision) {
        throw new Error('The coordinated wish list was replaced by an older revision.');
      }
      const legacyChanged = stored !== null && reconcileLegacy(document, legacy);
      const { result, changed } = operation(document);
      if (stored === null || legacyChanged || changed) {
        document.revision += 1;
        localStorage.setItem(key, JSON.stringify(document));
      }
      latestRevision = document.revision;
      return { document, result };
    });
  }

  return {
    key,
    refresh: () => locked(() => ({ result: undefined, changed: false })),
    change: (change: LocalWishlistChange<T>, retainChanged = false, proceed: () => boolean = () => true) =>
      locked((document) => {
        if (!proceed()) return { result: 'cancelled' as const, changed: false };
        const result = applyChange(document, change, retainChanged);
        return { result, changed: result !== 'changed' };
      }),
    resolve: (id: string, keepProposed: boolean) => locked((document) => {
      const conflict = document.conflicts.find((entry) => entry.id === id);
      if (!conflict) return { result: 'missing' as const, changed: false };
      const current = document.items.find((entry) => entry.wishlistId === conflict.wishlistId) ?? null;
      if (!sameValue(current, conflict.current)) {
        conflict.current = current;
        return { result: 'changed' as const, changed: true };
      }
      if (keepProposed) document.items = replaceItem(document.items, conflict.wishlistId, conflict.proposed);
      document.conflicts = document.conflicts.filter((entry) => entry.id !== id);
      return { result: 'resolved' as const, changed: true };
    }),
  };
}
