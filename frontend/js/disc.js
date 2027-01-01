// A closed block that opens (details/summary: keyboard and screen-reader friendly). Used by the professional screens and the customer page.
import { el } from "./dom.js";

export const det = (title, kids, open = false) => el("details", { class: "disc", ...(open ? { open: true } : {}) }, el("summary", {}, title), el("div", { class: "disc-body" }, ...kids));
