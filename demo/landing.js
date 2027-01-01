// Demo landing: signs the professional in (fake session, terms accepted), resets the demo state, copies the example sentence.
const SESSION = { access_token: "demo.token", refresh_token: "demo-refresh", expires_at: Math.floor(Date.now() / 1000) + 31536000, email: "demo@example.test" };
const enter = () => { sessionStorage.setItem("ms.session", JSON.stringify(SESSION)); sessionStorage.setItem("ms.terms", "1"); };
for (const a of document.querySelectorAll("a[data-pro]")) a.addEventListener("click", enter);
const forgetPhone = () => { for (const k of ["ms.role", "ms.jobs"]) localStorage.removeItem(k); }; // the app's own memory on this phone
document.getElementById("enter-app").addEventListener("click", () => { localStorage.removeItem("ms.role"); sessionStorage.removeItem("ms.session"); });
const status = document.getElementById("reset-status");
document.getElementById("reset").addEventListener("click", () => { sessionStorage.clear(); forgetPhone(); status.textContent = "הדמו התחיל מחדש. הנתונים חזרו להתחלה."; });
document.getElementById("copy").addEventListener("click", async () => {
  const t = document.getElementById("sentence").textContent;
  try { await navigator.clipboard.writeText(t); status.textContent = "המשפט הועתק. הדביקו אותו בתיבה בבית."; } catch { status.textContent = "אפשר לסמן ולהעתיק את המשפט ידנית."; }
});
