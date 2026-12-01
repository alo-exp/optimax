(function () {
  var theme = null;
  try { theme = localStorage.getItem('optimax-theme'); } catch (error) { /* storage unavailable */ }
  if (theme !== 'light' && theme !== 'dark') theme = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  document.documentElement.dataset.theme = theme;
})();
