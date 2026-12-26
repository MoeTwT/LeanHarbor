// Apply the saved palette before the stylesheet paints. Storage may be disabled.
(() => {
  const root = document.documentElement;
  const key = 'leanharbor.theme';
  const system = matchMedia('(prefers-color-scheme: dark)');
  let choice = 'system';
  const normalize = value => ['light', 'dark'].includes(value) ? value : 'system';
  try { choice = normalize(localStorage.getItem(key)); } catch {}
  function apply() {
    const next = choice === 'system' ? (system.matches ? 'dark' : 'light') : choice;
    if (root.dataset.theme && root.dataset.theme !== next) {
      root.classList.add('switchingTheme');
      requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove('switchingTheme')));
    }
    root.dataset.theme = next;
    root.dataset.preference = choice;
    const picker = document.getElementById('theme');
    if (picker) {
      picker.value = choice;
      picker.parentElement.title = picker.getAttribute('aria-label') + ' · ' + picker.selectedOptions[0].text;
    }
  }
  apply();
  system.addEventListener('change', apply);
  window.addEventListener('storage', event => {
    if (event.key === key || event.key === null) {
      choice = normalize(event.newValue);
      apply();
    }
  });
  document.addEventListener('DOMContentLoaded', () => {
    apply();
    document.getElementById('theme').addEventListener('change', event => {
      choice = normalize(event.target.value);
      apply();
      try { localStorage.setItem(key, choice); } catch {}
    });
  });
})();
