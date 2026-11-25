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

const editor = document.querySelector(".daily-editor");
if (editor) {
  const rows = [...editor.querySelectorAll("tbody tr")];
  const save = editor.querySelector("button:not([type])");
  function updateDraft() {
    const dirty = rows.some(row => [...row.querySelectorAll('input:not([type=hidden])')].some(input =>
      input.type === "checkbox" ? input.checked !== input.defaultChecked :
      input.value === "" || Number(input.value) !== Number(input.defaultValue)));
    editor.elements.reason.required = rows.some(row => {
      const stop = row.querySelector('input[type=checkbox]');
      return stop.checked && !stop.defaultChecked;
    });
    save.disabled = !dirty || !editor.matches(":valid");
  }
  editor.addEventListener("input", updateDraft);
  editor.addEventListener("reset", () => requestAnimationFrame(updateDraft));
  editor.addEventListener("click", event => {
    const step = event.target.closest("[data-step]");
    if (!step) return;
    const input = step.parentElement.querySelector("input");
    input.value = Math.max(0, Number(input.value) + Number(step.dataset.step)).toFixed(2);
    updateDraft();
  });
  updateDraft();
}
