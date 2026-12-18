(() => {
  const config = document.currentScript.previousElementSibling;
  const [path, token, limit, initial] = JSON.parse(config.textContent);
  config.remove();
  const items = new Map(Object.entries(initial));
  const encoder = new TextEncoder();
  const endpoint = new URL(path, location.href);
  const pending = [];
  let saving = false;

  async function flush() {
    if (saving) return;
    saving = true;
    while (pending.length) {
      const body = pending.shift();
      try {
        const response = await fetch(endpoint, {
          method: 'POST',
          credentials: 'omit',
          body,
          keepalive: encoder.encode(body).length <= 64 * 1024,
        });
        if (!response.ok) throw new Error(`KKApps storage HTTP ${response.status}`);
      } catch (error) {
        console.error('KKApps could not save localStorage', error);
        const showNotice = () => {
          if (document.getElementById('kkapps-storage-error')) return;
          const notice = document.createElement('div');
          notice.id = 'kkapps-storage-error';
          notice.setAttribute('role', 'alert');
          notice.style.cssText = 'position:fixed;bottom:12px;left:12px;right:12px;z-index:2147483647;padding:10px 14px;border-radius:8px;background:#2f2414;color:#fff;font:14px sans-serif';
          notice.textContent = 'kkbot 未能保存部分应用改动。请保留当前页面，并使用应用的备份功能保存数据。';
          document.body.append(notice);
        };
        if (document.body) showNotice();
        else document.addEventListener('DOMContentLoaded', showNotice, { once: true });
      }
    }
    saving = false;
  }

  function save(operation, key = '', value = '') {
    pending.push(JSON.stringify([token, operation, key, value]));
    void flush();
  }

  const storage = {
    get length() { return items.size; },
    key(index) { return Array.from(items.keys())[Number(index) >>> 0] ?? null; },
    getItem(key) { return items.get(String(key)) ?? null; },
    setItem(key, value) {
      key = String(key);
      value = String(value);
      if (items.get(key) === value) return;
      const updated = new Map(items);
      updated.set(key, value);
      if (encoder.encode(JSON.stringify(Object.fromEntries(updated))).length > limit) {
        throw new DOMException('KKApps storage quota exceeded', 'QuotaExceededError');
      }
      items.set(key, value);
      save('set', key, value);
    },
    removeItem(key) {
      key = String(key);
      items.delete(key);
      save('remove', key);
    },
    clear() {
      items.clear();
      save('clear');
    },
  };

  Object.defineProperty(window, 'localStorage', {
    enumerable: true,
    value: new Proxy(storage, {
      get(target, key, receiver) {
        if (typeof key !== 'string' || Reflect.has(target, key)) return Reflect.get(target, key, receiver);
        return items.get(key);
      },
      set(_target, key, value) {
        if (typeof key !== 'string') return false;
        storage.setItem(key, value);
        return true;
      },
      deleteProperty(_target, key) {
        if (typeof key !== 'string') return false;
        storage.removeItem(key);
        return true;
      },
      has(target, key) { return Reflect.has(target, key) || items.has(key); },
      ownKeys() { return [...items.keys()]; },
      getOwnPropertyDescriptor(target, key) {
        if (items.has(key) && !Reflect.has(target, key)) {
          return { configurable: true, enumerable: true, writable: true, value: items.get(key) };
        }
        return Reflect.getOwnPropertyDescriptor(target, key);
      },
    }),
  });
})();
