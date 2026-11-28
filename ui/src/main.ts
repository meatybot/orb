import { mount } from "svelte";
import "./app.css";
import App from "./App.svelte";
import { applyTheme } from "./lib/theme";

// Before mount, so the first paint already uses the right palette.
applyTheme();
mount(App, { target: document.getElementById("app")! });
