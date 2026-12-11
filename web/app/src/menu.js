import './theme.js';
const byId = id => document.getElementById(id);
  const menu = document.querySelector('.menu');
  const menuLinks = byId('mobile-nav');
  function closeMenu() {
    menuLinks.classList.remove('open');
    menu.setAttribute('aria-expanded', 'false');
  }
  menu.addEventListener('click', () => {
    menu.setAttribute('aria-expanded', String(menuLinks.classList.toggle('open')));
  });
  for (const link of menuLinks.querySelectorAll('a')) link.addEventListener('click', closeMenu);
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && menuLinks.classList.contains('open')) {
      closeMenu();
      menu.focus();
    }
  });
