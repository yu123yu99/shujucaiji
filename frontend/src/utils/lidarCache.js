/**
 * HTML5 IndexedDB 点云二级离线持久化缓存助手
 */

export const openLidarDB = () => {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open('LidarCacheDB', 1);
    request.onupgradeneeded = (e) => {
      const db = e.target.result;
      if (!db.objectStoreNames.contains('pointclouds')) {
        db.createObjectStore('pointclouds', { keyPath: 'imageId' });
      }
    };
    request.onsuccess = (e) => resolve(e.target.result);
    request.onerror = (e) => reject(e.target.error);
  });
};

export const getCachedPointCloud = async (imageId) => {
  try {
    const db = await openLidarDB();
    return new Promise((resolve, reject) => {
      const tx = db.transaction('pointclouds', 'readonly');
      const store = tx.objectStore('pointclouds');
      const req = store.get(imageId);
      req.onsuccess = () => resolve(req.result ? req.result.points : null);
      req.onerror = () => reject(req.error);
    });
  } catch (err) {
    console.warn("IndexedDB read error:", err);
    return null;
  }
};

export const setCachedPointCloud = async (imageId, points) => {
  try {
    const db = await openLidarDB();
    return new Promise((resolve, reject) => {
      const tx = db.transaction('pointclouds', 'readwrite');
      const store = tx.objectStore('pointclouds');
      const req = store.put({ imageId, points, timestamp: Date.now() });
      req.onsuccess = () => resolve();
      req.onerror = () => reject(req.error);
    });
  } catch (err) {
    console.warn("IndexedDB write error:", err);
  }
};
