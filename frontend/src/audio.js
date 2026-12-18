// Play buttons of the running order: one shared player, so only one music plays at a time.
export function initAudio(buttons) {
  const player = new Audio();
  const status = document.getElementById("audio-stato");
  let current = null;

  function mark(button, playing) {
    button.textContent = playing ? "⏸" : "▶";
    button.setAttribute("aria-pressed", String(playing));
  }

  function fail() {
    status.textContent = "Impossibile riprodurre la musica.";
    if (current) mark(current, false);
    current = null;
  }

  player.addEventListener("play", () => current && mark(current, true));
  player.addEventListener("pause", () => current && mark(current, false));
  player.addEventListener("error", fail);

  buttons.forEach((button) => {
    button.addEventListener("click", () => {
      status.textContent = "";
      if (current !== button) {
        if (current) mark(current, false);
        current = button;
        player.src = button.dataset.audio;
      } else if (!player.paused) {
        player.pause();
        return;
      }
      mark(button, true);
      // AbortError only means another button was pressed while this one was still loading.
      player.play().catch((error) => error.name !== "AbortError" && fail());
    });
  });
}
