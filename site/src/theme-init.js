(function () {
  var theme = null;
  try { theme = localStorage.getItem('optimax-theme'); } catch (error) { /* storage unavailable */ }
  if (theme !== 'light' && theme !== 'dark') theme = 'light';
  document.documentElement.dataset.theme = theme;
  document.documentElement.classList.add('js');
})();
