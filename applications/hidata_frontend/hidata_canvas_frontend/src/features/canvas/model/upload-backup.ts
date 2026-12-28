export type CanvasUploadBackup = {
  id: string;
  userId: number;
  canvasId: string;
  nodeId: string;
  file: File;
};
export function createCanvasUploadBackupStore() {
  function transact<T>(
    mode: IDBTransactionMode,
    operation: (store: IDBObjectStore) => IDBRequest<T>,
  ) {
    return new Promise<T>((resolve, reject) => {
      let db: IDBDatabase | undefined;
      let transaction: IDBTransaction | undefined;
      let finished = false;
      const finish = (error?: unknown, value?: T) => {
        if (finished) return;
        finished = true;
        clearTimeout(timeout);
        db?.close();
        if (error) reject(error);
        else resolve(value as T);
      };
      const timeout = setTimeout(() => {
        transaction?.abort();
        finish(new Error("本地素材备份超时"));
      }, 10000);
      const open = indexedDB.open("hidata.canvas.upload-backup.v1", 1);
      open.onupgradeneeded = () =>
        open.result.createObjectStore("files", { keyPath: "id" });
      open.onerror = () =>
        finish(open.error || new Error("本地素材备份不可用"));
      open.onblocked = () =>
        finish(new Error("请关闭旧标签页后重试本地素材备份"));
      open.onsuccess = () => {
        db = open.result;
        if (finished) {
          db.close();
          return;
        }
        try {
          transaction = db.transaction("files", mode);
          const request = operation(transaction.objectStore("files"));
          transaction.oncomplete = () => finish(undefined, request.result);
          transaction.onabort = () =>
            finish(transaction?.error || new Error("本地素材备份失败"));
          transaction.onerror = () =>
            finish(transaction?.error || new Error("本地素材备份失败"));
        } catch (error) {
          finish(error);
        }
      };
    });
  }
  return {
    put: (record: CanvasUploadBackup) =>
      transact<IDBValidKey>("readwrite", (store) => store.put(record)),
    get: (id: string) =>
      transact<CanvasUploadBackup | undefined>("readonly", (store) =>
        store.get(id),
      ),
    remove: (id: string) =>
      transact<undefined>("readwrite", (store) => store.delete(id)),
  };
}
