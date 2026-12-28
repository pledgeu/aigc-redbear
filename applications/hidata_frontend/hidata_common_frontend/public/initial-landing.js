if (window.location.pathname === '/' || window.location.pathname === '/home') {
  document.documentElement.setAttribute('data-landing-entry', 'true')
  try {
    document.documentElement.dataset.creatorTheme = localStorage.getItem('hidataai.creator-home.theme') === 'light' ? 'light' : 'dark'
  } catch {
    document.documentElement.dataset.creatorTheme = 'dark'
  }
}
