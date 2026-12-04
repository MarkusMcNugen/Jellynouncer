// Applies the saved color theme before the page first paints. The saved choice is "light", "dark", or "system"
// (the default), which follows the operating system's setting.
(function () {
  var saved;
  try {
    saved = window.localStorage.getItem('theme');
  } catch {
    saved = null;
  }
  var dark = saved === 'dark' || (saved !== 'light' && window.matchMedia('(prefers-color-scheme: dark)').matches);
  document.documentElement.classList.toggle('dark', dark);
})();
