for (const button of document.querySelectorAll("[data-add-form]")) {
  const prefix = button.dataset.addForm;
  const total = document.getElementById(`id_${prefix}-TOTAL_FORMS`);
  const template = document.getElementById(button.dataset.template);
  const target = document.getElementById(button.dataset.target);
  if (!total || !template || !target) continue;
  button.hidden = false;
  button.addEventListener("click", () => {
    const index = Number(total.value);
    target.insertAdjacentHTML("beforeend", template.innerHTML.replaceAll("__prefix__", String(index)));
    total.value = String(index + 1);
    target.lastElementChild.querySelector("select, input:not([type=hidden])")?.focus();
  });
}
