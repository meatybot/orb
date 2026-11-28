<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { apiUrl, enc } from "../lib/api";

  let { instance }: { instance: string } = $props();

  let lines = $state<string[]>([]);
  let follow = $state(true);
  let filter = $state("");
  let pane: HTMLPreElement | undefined = $state();

  $effect(() => {
    lines = [];
    const es = new EventSource(apiUrl(`/instances/${enc(instance)}/logs/follow`, undefined, true));
    es.onmessage = (e) => {
      lines = [...lines.slice(-4999), JSON.parse(e.data) as string];
    };
    return () => es.close();
  });

  $effect(() => {
    void lines.length;
    if (follow && pane) pane.scrollTop = pane.scrollHeight;
  });

  const shown = $derived(filter ? lines.filter((l) => l.toLowerCase().includes(filter.toLowerCase())) : lines);
</script>

<div class="stack">
  <div class="row">
    <input type="search" bind:value={filter} placeholder="filter" aria-label="Filter log" style="width:240px" />
    <label class="check"><input type="checkbox" bind:checked={follow} /> follow</label>
    <span class="grow"></span>
    <span class="muted small">Cloud Hypervisor log for {instance} · {lines.length} lines</span>
  </div>
  <pre class="logpane" bind:this={pane} data-testid="log-pane">{shown.join("\n") || "waiting for log lines…"}</pre>
</div>
