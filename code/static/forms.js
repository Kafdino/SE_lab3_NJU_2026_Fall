// Keep the original button label until the browser has accepted the form.
document.addEventListener("submit", (event) => {
  const form = event.target;
  const button = event.submitter;
  if (!button || form.method.toLowerCase() !== "post") return;

  const toggledOff = form.querySelector('input[name="active"][data-original="1"]:not(:checked)');
  if (toggledOff && !window.confirm(form.dataset.disableMessage || "确认停用这条记录？")) {
    event.preventDefault();
    return;
  }
  button.disabled = true;
  button.setAttribute("aria-busy", "true");
});

window.addEventListener("pageshow", () => {
  for (const button of document.querySelectorAll('button[aria-busy="true"]')) {
    button.disabled = false;
    button.removeAttribute("aria-busy");
  }
});
