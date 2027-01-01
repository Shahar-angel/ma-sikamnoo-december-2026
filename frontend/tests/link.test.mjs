import { test } from "node:test";
import assert from "node:assert/strict";
import { findToken } from "../js/link.js";

const T = "a".repeat(42) + "_", O = ["https://app.example.test"];
const url = `https://app.example.test/pages/portal.html#${T}`;

test("our link is found alone, inside a message, with text and punctuation around it", () => {
  for (const s of [url, `  ${url}\n`, `היי דנה,\nלאישור: ${url}\nתודה`, `${url}.`, `(${url})`, `${url}‏`, `https://other.test/x ואז ${url}`]) assert.equal(findToken(s, O), T, s);
});

test("anything else is refused", () => {
  for (const s of ["", null, "שלום", T, "<script>alert(1)</script>", `https://evil.test/pages/portal.html#${T}`, `https://app.example.test.evil.test/portal.html#${T}`,
    `https://app.example.test@evil.test/portal.html#${T}`, `https://app.example.test/pages/login.html#${T}`, `https://app.example.test/pages/portal.html?t=${T}`,
    `${url.slice(0, -1)}`, `${url}x`, "javascript:alert(1)", "https://["]) assert.equal(findToken(s, O), null, String(s));
});
