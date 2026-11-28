<!--
SPDX-FileCopyrightText: 2026 meatybot <321950518+meatybot@users.noreply.github.com>

SPDX-License-Identifier: AGPL-3.0-or-later
-->

<script lang="ts">
  import { Terminal } from "@xterm/xterm";
  import { FitAddon } from "@xterm/addon-fit";
  import "@xterm/xterm/css/xterm.css";
  import { wsUrl } from "../lib/api";
  import { terminalTheme } from "../lib/theme";

  // kind: "terminal" = guest shell over cocoon-agent; "console" = serial console.
  let { instance, kind = "terminal" }: { instance: string; kind?: "terminal" | "console" } = $props();

  let host: HTMLDivElement | undefined = $state();
  let status = $state<"connecting" | "connected" | "closed">("connecting");
  let generation = $state(0);

  $effect(() => {
    void generation;
    if (!host) return;
    const term = new Terminal({ cursorBlink: true, fontSize: 13, fontFamily: "ui-monospace, Menlo, monospace",
      theme: terminalTheme, scrollback: 5000 });
    const fit = new FitAddon();
    term.loadAddon(fit);
    term.open(host);
    fit.fit();
    status = "connecting";
    const ws = new WebSocket(wsUrl(`/instances/${encodeURIComponent(instance)}/${kind}`,
      { cols: term.cols, rows: term.rows }));
    ws.binaryType = "arraybuffer";
    ws.onopen = () => {
      status = "connected";
      if (kind === "console") ws.send("\r");
      term.focus();
    };
    ws.onclose = () => {
      status = "closed";
      term.write("\r\n\x1b[90m[disconnected]\x1b[0m\r\n");
    };
    ws.onmessage = (e) => {
      if (typeof e.data === "string") {
        try {
          const msg = JSON.parse(e.data);
          if ("exit" in msg) term.write(`\r\n\x1b[90m[exited ${msg.exit}]\x1b[0m\r\n`);
        } catch {
          term.write(e.data);
        }
      } else term.write(new Uint8Array(e.data));
    };
    const enc = new TextEncoder();
    const sub = term.onData((d) => ws.readyState === WebSocket.OPEN && ws.send(enc.encode(d)));
    const sendSize = () => ws.readyState === WebSocket.OPEN && ws.send(JSON.stringify({ resize: [term.cols, term.rows] }));
    const resize = term.onResize(sendSize);
    const ro = new ResizeObserver(() => fit.fit());
    ro.observe(host);
    return () => {
      ro.disconnect();
      sub.dispose();
      resize.dispose();
      ws.close();
      term.dispose();
    };
  });
</script>

<div class="stack" data-testid="{kind}-pane">
  <div class="row">
    <span class="badge {status === 'connected' ? 'running' : status === 'closed' ? 'stopped' : 'busy'}"
      data-testid="{kind}-status">{status}</span>
    <span class="muted small">
      {kind === "terminal" ? "Root shell inside the guest via cocoon-agent." : "Serial console (hvc0). Log in with the image's credentials."}
    </span>
    <span class="grow"></span>
    <button class="btn sm" onclick={() => generation++}>Reconnect</button>
  </div>
  <div class="term" bind:this={host}></div>
</div>
