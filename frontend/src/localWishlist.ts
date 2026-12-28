export type LocalWishlistEntry = { wishlistId: string };

export type LocalWishlistConflict<T extends LocalWishlistEntry> = {
  id: string;
  wishlistId: string;
  base: T | null;
  proposed: T | null;
  current: T | null;
};

export type SyncedWishlistRecord<T extends LocalWishlistEntry> = {
  wishlistId: string;
  revision: number;
  item: T | null;
};

export type SyncedWishlistConflict<T extends LocalWishlistEntry> = {
  wishlistId: string;
  base: T | null;
  proposed: T | null;
  current: T | null;
  serverRevision: number;
};

export type LocalWishlistDocument<T extends LocalWishlistEntry> = {
  version: 2;
  revision: number;
  legacySnapshot: string | null;
  items: T[];
  conflicts: LocalWishlistConflict<T>[];
  synced: SyncedWishlistRecord<T>[];
  deleted: string[];
  serverConflicts: SyncedWishlistConflict<T>[];
};

export type LocalWishlistChange<T extends LocalWishlistEntry> = {
  wishlistId: string;
  base: T | null;
  proposed: T | null;
};

type ChangeResult = 'applied' | 'conflict' | 'changed';

export function sameWishlistValue(a: unknown, b: unknown) {
  const sortObject = (_key: string, value: unknown) =>
    value && typeof value === 'object' && !Array.isArray(value)
      ? Object.fromEntries(Object.entries(value).sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0))
      : value;
  return JSON.stringify(a, sortObject) === JSON.stringify(b, sortObject);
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
    if (!value || typeof value !== 'object' || !('version' in value) || (value.version !== 1 && value.version !== 2)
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
    const readItem = (item: unknown, id: string) => {
      if (item === null) return null;
      const [parsed] = validateItems([item]);
      if (parsed.wishlistId !== id) throw new Error('Invalid synced wish-list item.');
      return parsed;
    };
    const readId = (entry: unknown) => {
      if (!entry || typeof entry !== 'object' || !('wishlistId' in entry)
        || typeof entry.wishlistId !== 'string' || !entry.wishlistId.trim()) {
        throw new Error('Invalid synced wish-list ID.');
      }
      return entry.wishlistId;
    };
    const synced: SyncedWishlistRecord<T>[] = [];
    const deleted: string[] = [];
    const serverConflicts: SyncedWishlistConflict<T>[] = [];
    if (value.version === 1) {
      for (const item of parseItems(value.legacySnapshot)) {
        if (!items.some((entry) => entry.wishlistId === item.wishlistId)) deleted.push(item.wishlistId);
      }
    } else {
      if (!('synced' in value) || !Array.isArray(value.synced)
        || !('deleted' in value) || !Array.isArray(value.deleted)
        || !('serverConflicts' in value) || !Array.isArray(value.serverConflicts)) {
        throw new Error('Invalid synced wish-list state.');
      }
      for (const entry of value.synced) {
        const id = readId(entry);
        if (synced.some((record) => record.wishlistId === id)
          || !('revision' in entry) || !Number.isSafeInteger(entry.revision) || entry.revision < 1
          || !('item' in entry)) throw new Error('Invalid synced wish-list record.');
        synced.push({ wishlistId: id, revision: entry.revision, item: readItem(entry.item, id) });
      }
      for (const id of value.deleted) {
        if (typeof id !== 'string' || !id.trim() || deleted.includes(id)
          || items.some((item) => item.wishlistId === id)) throw new Error('Invalid wish-list deletion.');
        deleted.push(id);
      }
      for (const entry of value.serverConflicts) {
        const id = readId(entry);
        if (serverConflicts.some((conflict) => conflict.wishlistId === id)
          || !('serverRevision' in entry) || !Number.isSafeInteger(entry.serverRevision)
          || entry.serverRevision < 1 || !('base' in entry) || !('proposed' in entry)
          || !('current' in entry)) throw new Error('Invalid server wish-list conflict.');
        serverConflicts.push({
          wishlistId: id, serverRevision: entry.serverRevision, base: readItem(entry.base, id),
          proposed: readItem(entry.proposed, id), current: readItem(entry.current, id),
        });
      }
    }
    return {
      version: 2, revision: value.revision, legacySnapshot: value.legacySnapshot,
      items, conflicts, synced, deleted, serverConflicts,
    };
  }

  function replaceItem(items: T[], id: string, item: T | null) {
    const remaining = items.filter((entry) => entry.wishlistId !== id);
    return item === null ? remaining : [item, ...remaining];
  }

  function validateServerRecords(value: unknown): SyncedWishlistRecord<T>[] {
    if (!Array.isArray(value)) throw new Error('Invalid server wish-list response.');
    const ids = new Set<string>();
    return value.map((entry: unknown) => {
      if (!entry || typeof entry !== 'object' || !('wishlistId' in entry)
        || typeof entry.wishlistId !== 'string' || !entry.wishlistId.trim() || ids.has(entry.wishlistId)
        || !('revision' in entry) || typeof entry.revision !== 'number'
        || !Number.isSafeInteger(entry.revision) || entry.revision < 1 || !('item' in entry)) {
        throw new Error('Invalid server wish-list record.');
      }
      const item = entry.item === null ? null : validateItems([entry.item])[0];
      if (item && item.wishlistId !== entry.wishlistId) throw new Error('Server wish-list ID does not match.');
      ids.add(entry.wishlistId);
      return { wishlistId: entry.wishlistId, revision: entry.revision, item };
    });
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
    if (sameWishlistValue(current, change.proposed)) return 'applied';
    if (!sameWishlistValue(current, change.base)) {
      if (retainChanged) return 'changed';
      addConflict(document, change, current);
      return 'conflict';
    }
    document.items = replaceItem(document.items, change.wishlistId, change.proposed);
    document.deleted = document.deleted.filter((id) => id !== change.wishlistId);
    if (change.proposed === null) document.deleted.push(change.wishlistId);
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
      if (!sameWishlistValue(base, proposed)) applyChange(document, { wishlistId: id, base, proposed }, false);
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
      const upgrading = stored !== null && JSON.parse(stored).version === 1;
      const document: LocalWishlistDocument<T> = stored === null
        ? { version: 2, revision: 0, legacySnapshot: legacy, items: parseItems(legacy),
          conflicts: [], synced: [], deleted: [], serverConflicts: [] }
        : parseDocument(stored);
      if (stored !== null && document.revision < latestRevision) {
        throw new Error('The coordinated wish list was replaced by an older revision.');
      }
      const legacyChanged = stored !== null && reconcileLegacy(document, legacy);
      const { result, changed } = operation(document);
      if (stored === null || upgrading || legacyChanged || changed) {
        document.revision += 1;
        localStorage.setItem(key, JSON.stringify(document));
      }
      latestRevision = document.revision;
      return { document, result };
    });
  }

  return {
    key,
    validateServerRecords,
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
      if (!sameWishlistValue(current, conflict.current)) {
        conflict.current = current;
        return { result: 'changed' as const, changed: true };
      }
      if (keepProposed) {
        document.items = replaceItem(document.items, conflict.wishlistId, conflict.proposed);
        document.deleted = document.deleted.filter((entry) => entry !== conflict.wishlistId);
        if (conflict.proposed === null) document.deleted.push(conflict.wishlistId);
      }
      document.conflicts = document.conflicts.filter((entry) => entry.id !== id);
      return { result: 'resolved' as const, changed: true };
    }),
    reconcileServer: (id: string, remote: SyncedWishlistRecord<T> | null, canWrite: boolean) =>
      locked((document) => {
        if (document.conflicts.some((conflict) => conflict.wishlistId === id)) {
          return { result: null, changed: false };
        }
        const base = document.synced.find((entry) => entry.wishlistId === id) ?? null;
        const local = document.items.find((item) => item.wishlistId === id) ?? null;
        const hasDeletion = document.deleted.includes(id);
        const existingConflict = document.serverConflicts.find((entry) => entry.wishlistId === id);
        if (existingConflict) {
          if (!remote || (base && (remote.revision < base.revision
              || (remote.revision === base.revision && !sameWishlistValue(remote.item, base.item))))
            || remote.revision < existingConflict.serverRevision
            || (remote.revision === existingConflict.serverRevision
              && !sameWishlistValue(remote.item, existingConflict.current))) {
            throw new Error('A previously observed server wish-list record changed without a newer revision.');
          }
          const updated = { ...existingConflict, proposed: local, current: remote.item, serverRevision: remote.revision };
          if (sameWishlistValue(existingConflict, updated)) return { result: null, changed: false };
          document.serverConflicts = document.serverConflicts.map((entry) => entry.wishlistId === id ? updated : entry);
          return { result: null, changed: true };
        }
        if (base && (!remote || remote.revision < base.revision)) {
          throw new Error('The server wish list was replaced by an older version.');
        }
        if (base && remote?.revision === base.revision && !sameWishlistValue(base.item, remote.item)) {
          throw new Error('The server wish list changed without a new revision.');
        }
        const remember = (record: SyncedWishlistRecord<T>) => {
          document.synced = [...document.synced.filter((entry) => entry.wishlistId !== id), record];
          document.deleted = document.deleted.filter((entry) => entry !== id);
        };
        const locallyChanged = hasDeletion || (base ? !sameWishlistValue(local, base.item) : local !== null);
        const remotelyChanged = remote !== null && (!base || remote.revision !== base.revision);
        if (!locallyChanged) {
          if (!remote || (base && !remotelyChanged)) return { result: null, changed: false };
          document.items = replaceItem(document.items, id, remote.item);
          remember(remote);
          return { result: null, changed: true };
        }
        if (remotelyChanged && remote) {
          if (sameWishlistValue(local, remote.item)) {
            remember(remote);
          } else {
            document.serverConflicts.push({
              wishlistId: id, base: base?.item ?? null, proposed: local,
              current: remote.item, serverRevision: remote.revision,
            });
          }
          return { result: null, changed: true };
        }
        return { result: canWrite ? { wishlistId: id, baseRevision: base?.revision ?? 0, item: local } : null, changed: false };
      }),
    acknowledgeServer: (record: SyncedWishlistRecord<T>, submitted: T | null) => locked((document) => {
      const base = document.synced.find((entry) => entry.wishlistId === record.wishlistId);
      if (base && base.revision > record.revision) throw new Error('The server acknowledged an older wish-list version.');
      document.synced = [...document.synced.filter((entry) => entry.wishlistId !== record.wishlistId), record];
      const current = document.items.find((item) => item.wishlistId === record.wishlistId) ?? null;
      if (sameWishlistValue(current, submitted)) document.deleted = document.deleted.filter((id) => id !== record.wishlistId);
      return { result: undefined, changed: true };
    }),
    resolveServer: (id: string, keepProposed: boolean) => locked((document) => {
      const conflict = document.serverConflicts.find((entry) => entry.wishlistId === id);
      if (!conflict) return { result: 'missing' as const, changed: false };
      const current = document.items.find((entry) => entry.wishlistId === id) ?? null;
      if (!sameWishlistValue(current, conflict.proposed)) {
        conflict.proposed = current;
        return { result: 'changed' as const, changed: true };
      }
      document.synced = [...document.synced.filter((entry) => entry.wishlistId !== id),
        { wishlistId: id, revision: conflict.serverRevision, item: conflict.current }];
      if (!keepProposed) {
        document.items = replaceItem(document.items, id, conflict.current);
        document.deleted = document.deleted.filter((entry) => entry !== id);
      }
      document.serverConflicts = document.serverConflicts.filter((entry) => entry.wishlistId !== id);
      return { result: 'resolved' as const, changed: true };
    }),
  };
}
