import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

export class MockEventSource {
  static instances = [];

  constructor(url, options = {}) {
    this.url = url;
    this.options = options;
    this.listeners = new Map();
    this.closed = false;
    MockEventSource.instances.push(this);
  }

  addEventListener(type, listener) {
    const existing = this.listeners.get(type) ?? [];
    existing.push(listener);
    this.listeners.set(type, existing);
  }

  removeEventListener(type, listener) {
    const existing = this.listeners.get(type) ?? [];
    this.listeners.set(
      type,
      existing.filter((item) => item !== listener)
    );
  }

  emit(type, data) {
    const event =
      typeof data === "string"
        ? { type, data }
        : { type, data: JSON.stringify(data) };
    for (const listener of this.listeners.get(type) ?? []) {
      listener(event);
    }
  }

  close() {
    this.closed = true;
  }
}

if (typeof window !== "undefined") {
  window.EventSource = MockEventSource;
  globalThis.EventSource = MockEventSource;
}

afterEach(() => {
  cleanup();
  window.localStorage.clear();
  window.history.replaceState({}, "", "/");
  MockEventSource.instances = [];
  vi.restoreAllMocks();
});
