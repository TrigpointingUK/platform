/**
 * Keeps settings in memory, until the page closes, where the browser has no
 * usable localStorage. Embedded browsers in Android apps can have it turned off,
 * which makes it null (PLATFORM-WEB-S), and blocking all cookies in Chrome makes
 * reading it throw. The Auth0 SDK needs it as well as our own code, so replace it
 * rather than guard each use. Import this file before anything else.
 *
 * Don't do the same for sessionStorage: lazyWithReload relies on it surviving a
 * reload, and without that it could reload the page for ever.
 */
class MemoryStorage {
  // Items are properties of the object, as in a real Storage, because the Auth0
  // SDK lists them with Object.keys().
  private get items() {
    return this as unknown as Record<string, string>;
  }

  get length(): number {
    return Object.keys(this).length;
  }

  key(index: number): string | null {
    return Object.keys(this)[index] ?? null;
  }

  getItem(key: string): string | null {
    return Object.keys(this).includes(key) ? this.items[key] : null;
  }

  setItem(key: string, value: string): void {
    this.items[key] = String(value);
  }

  removeItem(key: string): void {
    delete this.items[key];
  }

  clear(): void {
    Object.keys(this).forEach((key) => this.removeItem(key));
  }
}

function hasLocalStorage(): boolean {
  try {
    return Boolean(window.localStorage);
  } catch {
    return false;
  }
}

if (!hasLocalStorage()) {
  Object.defineProperty(window, "localStorage", {
    value: new MemoryStorage(),
    configurable: true,
  });
}

export {}; // TypeScript only treats files with an import or export as modules
