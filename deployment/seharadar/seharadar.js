/* Edition owns the interactions; expose their state and labels to readers. */
const menu = document.querySelector(".gh-burger");
menu.addEventListener("click", () => requestAnimationFrame(() => {
    menu.setAttribute("aria-expanded", String(document.body.classList.contains("is-head-open")));
}));
