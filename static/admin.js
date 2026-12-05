document.querySelectorAll(".status-select").forEach((select) => {
  select.addEventListener("change", async () => {
    await fetch(`/api/admin/appointments/${select.dataset.id}`, {
      method: "PATCH",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({status: select.value}),
    });
  });
});
