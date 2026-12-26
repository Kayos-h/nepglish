/* Nepglish — landing page interactions (vanilla JS, no dependencies)
   Header scroll state · progress · mobile menu · reveals · FAQ · demo switchboard */
(() => {
  'use strict';

  const doc = document;
  const root = doc.documentElement;
  root.classList.add('js');
  window.addEventListener('error', () => root.classList.remove('js'));

  const $ = (sel, ctx = doc) => ctx.querySelector(sel);
  const $$ = (sel, ctx = doc) => Array.from(ctx.querySelectorAll(sel));
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

  /* year */
  $$('[data-year]').forEach((el) => { el.textContent = String(new Date().getFullYear()); });

  /* header + progress */
  const header = $('[data-header]');
  const progressBar = $('[data-progress]');
  let ticking = false;
  const updateScrollUI = () => {
    ticking = false;
    const y = window.scrollY || 0;
    if (header) header.classList.toggle('is-scrolled', y > 14);
    if (progressBar) {
      const max = root.scrollHeight - window.innerHeight;
      const p = max > 0 ? Math.min(1, Math.max(0, y / max)) : 0;
      progressBar.style.transform = `scaleX(${p})`;
    }
  };
  const requestScrollUI = () => {
    if (ticking) return;
    ticking = true;
    window.requestAnimationFrame(updateScrollUI);
  };
  window.addEventListener('scroll', requestScrollUI, { passive: true });
  window.addEventListener('resize', requestScrollUI);
  updateScrollUI();

  /* mobile menu */
  const menuBtn = $('[data-menu-btn]');
  const nav = $('[data-nav]');
  const setMenu = (open) => {
    if (!menuBtn || !nav) return;
    menuBtn.setAttribute('aria-expanded', String(open));
    menuBtn.setAttribute('aria-label', open ? 'Close menu' : 'Open menu');
    nav.classList.toggle('is-open', open);
    if (header) header.classList.toggle('is-menu', open);
    doc.body.classList.toggle('nav-open', open);
  };
  if (menuBtn && nav) {
    const isOpen = () => menuBtn.getAttribute('aria-expanded') === 'true';
    menuBtn.addEventListener('click', (e) => { e.stopPropagation(); setMenu(!isOpen()); });
    nav.addEventListener('click', (e) => { const a = e.target.closest('a'); if (a && isOpen()) setMenu(false); });
    doc.addEventListener('keydown', (e) => { if (e.key === 'Escape' && isOpen()) setMenu(false); });
    doc.addEventListener('click', (e) => { if (isOpen() && header && !header.contains(e.target)) setMenu(false); });
    window.matchMedia('(min-width: 1021px)').addEventListener('change', (e) => { if (e.matches) setMenu(false); });
  }

  /* reveals */
  const revealEls = $$('[data-reveal]');
  $$('[data-stagger]').forEach((group) => {
    $$('[data-reveal]', group).forEach((el, i) => el.style.setProperty('--reveal-delay', `${Math.min(i, 5) * 70}ms`));
  });
  if (reduceMotion.matches || !('IntersectionObserver' in window)) {
    revealEls.forEach((el) => el.classList.add('is-in'));
  } else {
    const io = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (!entry.isIntersecting) return;
        entry.target.classList.add('is-in');
        io.unobserve(entry.target);
      });
    }, { rootMargin: '0px 0px -6% 0px', threshold: 0.06 });
    revealEls.forEach((el) => io.observe(el));
  }

  /* FAQ: only one open at a time */
  $$('[data-faq]').forEach((list) => {
    const items = $$('details', list);
    items.forEach((item) => {
      item.addEventListener('toggle', () => {
        if (!item.open) return;
        items.forEach((other) => { if (other !== item && other.open) other.open = false; });
      });
    });
  });

  /* ------------------------------------------------------- switchboard demo */
  const DEMOS = [
    {
      in: 'mero account ko balance kati cha? aaja 10:30 baje meeting cha',
      o1: 'मेरो account को balance कति छ? आज 10:30 बजे meeting छ',
      o2: 'What is my account balance? There is a meeting at 10:30 today.',
      tokens: [
        ['t-green', 'mero → मेरो'], ['t-blue', 'account · English'], ['t-green', 'cha → छ'],
        ['t-gray', '10:30 · kept'], ['t-blue', 'meeting · English'],
      ],
      caption: 'Example 1 of 3 · mixed office chat',
    },
    {
      in: 'mero phone 5000 ho , charge xaina .',
      o1: 'मेरो phone 5000 हो , charge छैन .',
      o2: 'My phone is 5000. There is no charge.',
      tokens: [
        ['t-green', 'mero → मेरो'], ['t-blue', 'phone · English'], ['t-gray', '5000 · kept'],
        ['t-green', 'xaina → छैन'],
      ],
      caption: 'Example 2 of 3 · half Devanagari, half English',
    },
    {
      in: 'mero naam ram ho',
      o1: 'मेरो नाम राम हो',
      o2: 'My name is Ram.',
      tokens: [
        ['t-green', 'mero → मेरो'], ['t-green', 'naam → नाम'], ['t-green', 'ram → राम'], ['t-green', 'ho → हो'],
      ],
      caption: 'Example 3 of 3 · short and simple',
    },
  ];

  const inEl = $('#demoIn');
  const o1El = $('#demoO1');
  const o2El = $('#demoO2');
  const tokensEl = $('#demoTokens');
  const captionEl = $('#demoCaption');
  const dots = $$('.sb-dotbtn');
  let current = 0;
  let demoTimer = null;

  const showDemo = (index, animate = true) => {
    if (!inEl || !o1El || !o2El || !tokensEl) return;
    current = ((index % DEMOS.length) + DEMOS.length) % DEMOS.length;
    const d = DEMOS[current];
    const apply = () => {
      inEl.textContent = d.in;
      o1El.textContent = d.o1;
      o2El.textContent = d.o2;
      tokensEl.innerHTML = d.tokens.map(([cls, label]) => `<span class="tchip ${cls}">${label}</span>`).join('');
      if (captionEl) captionEl.textContent = d.caption;
      dots.forEach((b, i) => b.classList.toggle('is-on', i === current));
    };
    if (!animate || reduceMotion.matches) { apply(); return; }
    [inEl, o1El, o2El, tokensEl].forEach((el) => el.classList.add('is-swapping'));
    window.setTimeout(() => {
      apply();
      [inEl, o1El, o2El, tokensEl].forEach((el) => el.classList.remove('is-swapping'));
    }, 240);
  };

  const restartTimer = () => {
    if (demoTimer) window.clearInterval(demoTimer);
    if (reduceMotion.matches) return;
    demoTimer = window.setInterval(() => showDemo(current + 1), 5200);
  };

  dots.forEach((btn) => btn.addEventListener('click', () => {
    showDemo(Number(btn.dataset.demo));
    restartTimer();
  }));
  const board = $('#switchboard');
  if (board) {
    board.addEventListener('mouseenter', () => { if (demoTimer) window.clearInterval(demoTimer); });
    board.addEventListener('mouseleave', restartTimer);
  }
  restartTimer();
})();
