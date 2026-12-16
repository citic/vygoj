// The drafts of the solution of the user in a problem: the files that they write, the copies of the
// files before Clear or Revert, and the arguments and input of the problems without test cases.
// The page keeps them in the browser (localStorage, or sessionStorage in a review), encrypted with
// AES-GCM under a key of the user that only the server makes (data-draft-key of #problem,
// draft_key() of browser_storage.py), so another user of the browser cannot read them, not even
// from the disk, nor get them in their own page. Each draft has a name (e.g. files:c), and the key
// of the storage that keeps it ends with the path of the problem, as the settings of the page.
// Encryption takes a while, so drafts are loaded and saved asynchronously

// Bytes of the random initialization vector of each encryption, the size that AES-GCM recommends
const IV_SIZE = 12;
// Bytes converted to characters at once: few enough to be the arguments of String.fromCharCode()
const CHUNK_SIZE = 0x8000;

// Returns the bytes (Uint8Array) in base64
function toBase64(bytes) {
  let text = '';
  for (let start = 0; start < bytes.length; start += CHUNK_SIZE) {
    text += String.fromCharCode(...bytes.subarray(start, start + CHUNK_SIZE));
  }
  return window.btoa(text);
}

// Returns the bytes (Uint8Array) of the text in base64. It throws if the text is not base64
function fromBase64(text) {
  return Uint8Array.from(window.atob(text), (char) => char.charCodeAt(0));
}

// Returns the key of the storage that keeps the draft of the name in this problem
function storageKey(name) {
  return `${name}:${window.location.pathname}`;
}

// Returns the parameters of AES-GCM for the draft of the name with the initialization vector. The
// key of its storage is its additional data, so a value moved to another draft does not decrypt
function algorithm(name, iv) {
  return { name: 'AES-GCM', iv, additionalData: new TextEncoder().encode(storageKey(name)) };
}

export default class Drafts {
  constructor(storage, key = null) {
    // Where the drafts are kept, localStorage or sessionStorage
    this.storage = storage; // Storage
    // The key that encrypts the drafts. Without it, the page keeps no drafts
    this.key = key; // CryptoKey or null
    // The number of the last save of each draft by name, so a save does not write when a newer
    // one started: each one writes when its encryption ends, in any order
    this.saves = new Map(); // Map of string to number
    // The names of the drafts with a save on its way
    this.pending = new Set(); // Set of string
  }

  // Returns the drafts of the page in the storage, encrypted with the key of the user in base64.
  // Without a valid key, or without Web Crypto (in pages that are not served over HTTPS), the page
  // keeps no drafts
  static async open(storage, encodedKey) {
    try {
      const raw = fromBase64(encodedKey ?? '');
      const usages = ['encrypt', 'decrypt'];
      const key = await window.crypto.subtle.importKey('raw', raw, 'AES-GCM', false, usages);
      return new Drafts(storage, key);
    } catch (error) {
      console.error(error);
      return new Drafts(storage);
    }
  }

  // Returns whether the key of the storage is the one of the draft of the name
  static isKeyOf(key, name) {
    return key === storageKey(name);
  }

  // True if the draft of the name is stored, or a save of it is on its way
  has(name) {
    return this.pending.has(name) || this.storage.getItem(storageKey(name)) !== null;
  }

  // Returns the text of the draft of the name, or null if there is none. A draft that the key
  // does not decrypt (written by another user or with another SECRET_KEY, or changed) is deleted
  async load(name) {
    const value = this.storage.getItem(storageKey(name));
    const text = await this.decrypt(name, value);
    // A save may have written a new value meanwhile
    if (text === null && value !== null && this.storage.getItem(storageKey(name)) === value) {
      this.storage.removeItem(storageKey(name));
    }
    return text;
  }

  // Returns the text of the value of the draft of the name, e.g. the new value of a storage event,
  // or null if it is null or the key does not decrypt it
  async decrypt(name, value) {
    if (!this.key || typeof value !== 'string') {
      return null;
    }
    try {
      const bytes = fromBase64(value);
      const [iv, encrypted] = [bytes.subarray(0, IV_SIZE), bytes.subarray(IV_SIZE)];
      const data = await window.crypto.subtle.decrypt(algorithm(name, iv), this.key, encrypted);
      return new TextDecoder().decode(data);
    } catch {
      return null;
    }
  }

  // Saves the text as the draft of the name. The last save of a draft wins, even if an older one
  // ends after it
  async save(name, text) {
    if (!this.key) {
      return;
    }
    const serial = (this.saves.get(name) ?? 0) + 1;
    this.saves.set(name, serial);
    this.pending.add(name);
    try {
      const iv = window.crypto.getRandomValues(new Uint8Array(IV_SIZE));
      const data = new TextEncoder().encode(text);
      const encrypted = await window.crypto.subtle.encrypt(algorithm(name, iv), this.key, data);
      if (this.saves.get(name) === serial) {
        const bytes = new Uint8Array(IV_SIZE + encrypted.byteLength);
        bytes.set(iv);
        bytes.set(new Uint8Array(encrypted), IV_SIZE);
        this.storage.setItem(storageKey(name), toBase64(bytes));
      }
    } catch (error) {
      // E.g. the storage is full. The draft keeps its last value
      console.error(error);
    } finally {
      if (this.saves.get(name) === serial) {
        this.pending.delete(name);
      }
    }
  }
}
