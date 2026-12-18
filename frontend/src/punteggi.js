// Scores page: every change is sent to the server, which validates it, saves it and returns the totale.
export function initPunteggi(container) {
  const status = document.getElementById("punteggi-stato");
  // One queue per row, so its requests reach the server in the order the user made them.
  const queues = new Map();
  // Rows whose values on screen are not saved.
  const unsaved = new Set();

  function show(text, color) {
    status.textContent = text;
    status.className = `sticky top-13 z-10 mb-2 min-h-5 bg-background ${color}`;
  }

  async function save(row) {
    const inputs = [...row.querySelectorAll("input[name]:not([readonly])")];
    const total = row.querySelector('input[name="totale"]');
    show("Salvataggio…", "text-muted");
    try {
      const response = await fetch(row.dataset.url, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": container.dataset.csrf },
        body: JSON.stringify(Object.fromEntries(inputs.map((i) => [i.name, i.value]))),
      });
      const data = await response.json().catch(() => null);
      inputs.forEach((input) => {
        const error = data?.errori?.[input.name];
        input.classList.toggle("border-danger", Boolean(error));
        input.setAttribute("aria-invalid", String(Boolean(error)));
        input.title = error || "";
      });
      if (!response.ok || !data) {
        const invalid = inputs.find((i) => data?.errori?.[i.name]);
        if (invalid) throw new Error(`${invalid.getAttribute("aria-label")}: ${invalid.title}`);
        throw new Error(data?.errore || "Ricarica la pagina.");
      }
      total.value = data.totale;
      unsaved.delete(row);
      if (unsaved.size) show("Salvato, ma altre righe non sono ancora salvate.", "text-warning");
      else show("Salvato.", "text-success");
    } catch (error) {
      // The totale no longer matches the values on screen.
      total.value = "";
      show(`Salvataggio non riuscito. ${error.message}`, "text-danger");
    }
  }

  container.addEventListener("change", (event) => {
    const row = event.target.closest("tr[data-url]");
    if (!row) return;
    unsaved.add(row);
    queues.set(row, (queues.get(row) || Promise.resolve()).then(() => save(row)));
  });

  window.addEventListener("beforeunload", (event) => {
    if (unsaved.size) event.preventDefault();
  });
}
