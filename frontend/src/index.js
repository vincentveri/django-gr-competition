import "./main.css";
import { initAudio } from "./audio";
import { initAggiungiRiga, initOrdineGara } from "./ordine-gara";
import { initPunteggi } from "./punteggi";

const ordineGara = document.getElementById("ordine-gara");
if (ordineGara) initOrdineGara(ordineGara);

const punteggi = document.getElementById("punteggi");
if (punteggi) initPunteggi(punteggi);

const aggiungiRiga = document.getElementById("aggiungi-riga");
if (aggiungiRiga) initAggiungiRiga(aggiungiRiga);

const audioButtons = document.querySelectorAll("button[data-audio]");
if (audioButtons.length) initAudio(audioButtons);

const root = document.documentElement;

// Theme toggle (initial theme is set by the inline script in base.html <head>)
const toggle = document.getElementById("theme-toggle");
if (toggle) {
  // Icons are switched in CSS (dark:hidden / dark:block), so only the attribute changes here.
  toggle.addEventListener("click", () => {
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try { localStorage.setItem("theme", next); } catch (e) {}
  });
}

// Mobile sidebar toggle
const burger = document.getElementById("sidebar-burger");
const sidebar = document.getElementById("sidebar");
if (burger && sidebar) {
  burger.addEventListener("click", () => {
    const open = sidebar.classList.toggle("hidden") === false;
    burger.setAttribute("aria-expanded", String(open));
  });
}

// Formset "add row" button (e.g. bulk athlete entry)
const addRow = document.getElementById("add-row");
if (addRow) {
  addRow.addEventListener("click", () => {
    const total = document.getElementById(addRow.dataset.total);
    const template = document.getElementById(addRow.dataset.template);
    const body = document.getElementById(addRow.dataset.body);
    const index = parseInt(total.value, 10);
    const html = template.innerHTML.replace(/__prefix__/g, String(index));
    body.insertAdjacentHTML("beforeend", html);
    total.value = String(index + 1);
  });
}

// Search filter for the athlete checklist (squadra form)
const atletiSearch = document.getElementById("atleti-search");
if (atletiSearch) {
  atletiSearch.addEventListener("input", () => {
    const q = atletiSearch.value.trim().toLowerCase();
    document.querySelectorAll("[data-atleta-option]").forEach((el) => {
      el.classList.toggle("hidden", !el.dataset.search.includes(q));
    });
  });
}
