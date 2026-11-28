<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  let { state, label }: { state: string; label?: string } = $props();
  const cls = $derived(
    ["running", "success", "ok", "PASS"].includes(state) ? "running"
    : ["paused", "warn", "WARN", "pause"].includes(state) ? "paused"
    : ["error", "failure", "FAIL"].includes(state) ? "error"
    : ["creating", "busy", "info"].includes(state) ? "busy" : "stopped");
</script>

<span class="badge {cls}" data-state={state}>{label ?? state}</span>
