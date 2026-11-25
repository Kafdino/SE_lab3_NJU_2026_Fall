// Keep the browser calendar and give typing and empty dates a consistent format.
for (const field of document.querySelectorAll(".date-field")) {
  const input = field.querySelector("input");
  if (input.type !== "date" || !input.showPicker) continue;
  const picker = document.createElement("input");
  picker.type = "date";
  picker.className = "native-picker";
  picker.tabIndex = -1;
  picker.setAttribute("aria-hidden", "true");

  const button = document.createElement("button");
  button.type = "button";
  button.className = "calendar-button";
  button.setAttribute("aria-label", field.textContent.trim() + "，打开日历");
  button.innerHTML = '<svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7"><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M7 3v5m10-5v5M3 11h18"/></svg>';

  input.type = "text";
  input.placeholder = input.required ? "年-月-日" : "不限日期";
  input.title = "日期格式为年-月-日，例如 2026-11-25";
  function syncDate() {
    picker.value = /^\d{4}-\d{2}-\d{2}$/.test(input.value) ? input.value : "";
    input.setCustomValidity(input.value === picker.value ? "" : "请输入有效日期，例如 2026-11-25");
  }
  input.addEventListener("input", syncDate);
  button.addEventListener("click", () => { syncDate(); picker.showPicker(); });
  picker.addEventListener("change", () => {
    input.value = picker.value;
    input.dispatchEvent(new Event("input", {bubbles: true}));
    input.focus();
  });
  input.form.addEventListener("reset", () => requestAnimationFrame(syncDate));
  field.append(picker, button);
  syncDate();
}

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
