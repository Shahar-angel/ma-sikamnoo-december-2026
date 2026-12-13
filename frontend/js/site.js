// Fills a marked placeholder (class "todo") with a value from the site settings. Text only; a link only for mailto: or tel:. No value: the placeholder stays.
export function fillSite(id, text, href) {
  const box = document.getElementById(id);
  if (!box || !text) return false;
  const a = href ? Object.assign(document.createElement("a"), { href, textContent: text }) : null;
  if (a) a.setAttribute("dir", "ltr");
  box.replaceChildren(a || text);
  box.classList.remove("todo");
  return true;
}
