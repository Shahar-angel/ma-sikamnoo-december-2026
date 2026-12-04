import { $, announce, el, openSheet, showErrors, stateBox } from "/js/dom.js";
$("#states").append(stateBox("loading", "טוענים…"), stateBox("empty", "אין כאן עדיין כלום"), stateBox("error", "משהו השתבש", () => announce("ניסיון חוזר")), stateBox("offline", "אין חיבור לרשת. בדקו את החיבור ונסו שוב.", () => announce("ניסיון חוזר")));
const mic = $("#mic");
mic.addEventListener("click", () => { const on = mic.getAttribute("aria-pressed") !== "true"; mic.setAttribute("aria-pressed", String(on)); $("#mic-label").textContent = on ? "מקליטים. לחצו לעצירה" : "לחצו כדי לדבר"; });
$("#sheet-open").addEventListener("click", (e) => openSheet("שכבה לדוגמה", el("p", {}, "תוכן השכבה"), e.currentTarget));
$("#form").addEventListener("submit", (e) => { e.preventDefault(); showErrors([$("#demo")], [{ input: $("#demo"), message: "יש להזין שם" }]); });
