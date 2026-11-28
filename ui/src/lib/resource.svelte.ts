// SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>
//
// SPDX-License-Identifier: AGPL-3.0-or-later

// A fetched resource that reloads on inventory events (and optionally on an interval).
import { live } from "./live.svelte";

export class Resource<T> {
  data = $state<T | undefined>(undefined);
  error = $state<string | null>(null);
  loading = $state(false);
  private seq = 0;

  constructor(private loader: () => Promise<T>) {}

  async load() {
    const mine = ++this.seq;
    this.loading = true;
    try {
      const out = await this.loader();
      if (mine === this.seq) {
        this.data = out;
        this.error = null;
      }
    } catch (e) {
      if (mine === this.seq) this.error = (e as Error).message;
    } finally {
      if (mine === this.seq) this.loading = false;
    }
  }
}

/** Create a resource bound to the component: loads now, on inventory ticks, and every `every` ms. */
export function resource<T>(loader: () => Promise<T>, every = 0): Resource<T> {
  const r = new Resource(loader);
  $effect(() => {
    void live.tick;
    r.load();
  });
  if (every) {
    $effect(() => {
      const id = setInterval(() => r.load(), every);
      return () => clearInterval(id);
    });
  }
  return r;
}
