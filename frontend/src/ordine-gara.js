import Sortable from "sortablejs";

// Insert form: offer only the apparatus available for the chosen athlete or squadra.
export function initAggiungiRiga(form) {
  const available = JSON.parse(document.getElementById("attrezzi-disponibili").textContent);
  const { partecipante, attrezzo } = form.elements;
  const options = [...attrezzo.options];

  function filter() {
    const ids = (available[partecipante.value] || []).map(String);
    const selected = attrezzo.value;
    attrezzo.replaceChildren(...options.filter((o) => !o.value || ids.includes(o.value)));
    // With a single apparatus there is nothing to choose.
    attrezzo.value = ids.length === 1 ? ids[0] : ids.includes(selected) ? selected : "";
  }

  partecipante.addEventListener("change", filter);
  filter();
}

// Running order page: drag & drop rows and change the apparatus, saving each change immediately.
export function initOrdineGara(container) {
  const body = container.querySelector("tbody");
  const status = document.getElementById("ordine-stato");

  // Requests run one at a time, so they reach the server in the order the user made them.
  let queue = Promise.resolve();
  let failed = false;

  function show(text, color) {
    status.textContent = text;
    status.className = `mb-2 min-h-5 ${color}`;
  }

  function save(url, payload, onSuccess = () => {}) {
    queue = queue.then(async () => {
      if (failed) return;
      show("Salvataggio…", "text-muted");
      try {
        const response = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRFToken": container.dataset.csrf },
          body: JSON.stringify(payload()),
        });
        const data = await response.json().catch(() => null);
        if (!response.ok || !data) throw new Error(data?.errore || "");
        onSuccess(data);
        show("Salvato.", "text-success");
      } catch (error) {
        // What is on screen may no longer match the database: stop until the page is reloaded.
        failed = true;
        sortable.option("disabled", true);
        container.querySelectorAll("select, button").forEach((s) => (s.disabled = true));
        show(`Salvataggio non riuscito. ${error.message} Ricarica la pagina.`, "text-danger");
      }
    });
  }

  function renumber() {
    body.querySelectorAll("[data-posizione]").forEach((cell, i) => (cell.textContent = i + 1));
  }

  // Times depend on the position, so the server sends them back after a reorder or a delete.
  function updateTimes(data) {
    [["orario", data.orari], ["pedana", data.pedana]].forEach(([name, times]) => {
      Object.entries(times).forEach(([id, time]) => {
        const cell = body.querySelector(`tr[data-id="${id}"] [data-${name}]`);
        if (cell) cell.textContent = time;
      });
    });
  }

  const sortable = Sortable.create(body, {
    handle: ".drag-handle",
    animation: 150,
    onEnd(event) {
      if (event.oldIndex === event.newIndex) return;
      const rows = [...body.querySelectorAll("tr[data-id]")];
      renumber();
      const ids = rows.map((row) => Number(row.dataset.id));
      save(container.dataset.urlRiordina, () => ({ ids }), updateTimes);
    },
  });

  body.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-elimina]");
    if (!button || !window.confirm("Eliminare questa riga dall'ordine di gara?")) return;
    const row = button.closest("tr");
    // Removed right away, so a drag made while the request is pending sends the right ids.
    row.remove();
    renumber();
    save(button.dataset.elimina, () => ({}), (data) => {
      updateTimes(data);
      if (!body.querySelector("tr[data-id]")) window.location.reload();
    });
  });

  body.addEventListener("change", (event) => {
    const select = event.target.closest("select[data-url]");
    if (!select) return;
    const attrezzo = Number(select.value);
    save(select.dataset.url, () => ({ attrezzo }), (data) => {
      // A change can swap the apparatus with another row of the same athlete or squadra.
      data.righe.forEach((riga) => {
        const other = body.querySelector(`tr[data-id="${riga.id}"] select`);
        if (!other) return;
        if (riga.attrezzo === null) {
          if (!other.querySelector('option[value=""]')) other.prepend(new Option("-- Seleziona", ""));
          other.value = "";
        } else {
          other.value = String(riga.attrezzo);
        }
      });
    });
  });
}
