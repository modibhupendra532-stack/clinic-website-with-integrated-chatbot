document.querySelectorAll(".status-select").forEach((select) => {
  select.addEventListener("change", async () => {
    const previousStatus = select.dataset.previousStatus || select.value;
    try {
      const response = await fetch(`/api/admin/appointments/${select.dataset.id}`, {
        method: "PATCH",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({status: select.value}),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "Unable to update appointment status.");
      select.dataset.previousStatus = select.value;
    } catch (error) {
      select.value = previousStatus;
      window.alert(error.message);
    }
  });
  select.dataset.previousStatus = select.value;
});
