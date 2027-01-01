// start.html, the app's first screen: which side of the app, asked once per phone. ?as=pro|customer is the "change side" link.
// Nothing is signed out and no saved job is touched; a signed-in professional is never asked.
import { hasSession } from "./auth.js";
import { role, setRole } from "./device.js";
import { $ } from "./dom.js";

const as = new URLSearchParams(location.search).get("as");
const chosen = as === "pro" || as === "customer" ? as : null;
if (chosen) setRole(chosen);
const side = chosen || role() || (hasSession() ? "pro" : null);
if (side === "pro") location.replace("/pages/home.html");
else if (side === "customer") location.replace("/pages/my.html");
else $("#ask").hidden = false;
