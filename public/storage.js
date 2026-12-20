const database = new Promise((resolve, reject) => {
  const request = indexedDB.open('neweader', 1);
  request.onupgradeneeded = () => {
    request.result.createObjectStore('library');
    request.result.createObjectStore('queue', { autoIncrement: true });
  };
  request.onsuccess = () => resolve(request.result);
  request.onerror = () => reject(request.error);
});

function requestValue(request) {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function transaction(stores, mode, work) {
  const db = await database;
  const tx = db.transaction(stores, mode);
  const completed = new Promise((resolve, reject) => {
    tx.oncomplete = resolve;
    tx.onabort = () => reject(tx.error);
  });
  const [value] = await Promise.all([work(tx), completed]);
  return value;
}

export function load() {
  return transaction(['library', 'queue'], 'readonly', async (tx) => {
    const queue = tx.objectStore('queue');
    const [library, keys, ops] = await Promise.all([
      requestValue(tx.objectStore('library').get('current')),
      requestValue(queue.getAllKeys()),
      requestValue(queue.getAll()),
    ]);
    return { library, keys, ops };
  });
}

export function enqueue(op) {
  return transaction(['queue'], 'readwrite', (tx) => requestValue(tx.objectStore('queue').add(op)));
}

export function accept(library, keys = []) {
  return transaction(['library', 'queue'], 'readwrite', (tx) => {
    tx.objectStore('library').put(library, 'current');
    for (const key of keys) tx.objectStore('queue').delete(key);
  });
}

export function clear() {
  return transaction(['library', 'queue'], 'readwrite', (tx) => {
    tx.objectStore('library').clear();
    tx.objectStore('queue').clear();
  });
}
