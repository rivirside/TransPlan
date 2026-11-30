/**
 * site-chrome.js — Shared nav & footer for all transplant.today pages.
 *
 * Injects nav into #nav-placeholder, footer into #footer-placeholder.
 * Footer variant is read from data-footer-variant attribute (default | simulator | advocacy).
 * Dispatches 'nav-ready' event after injection so dark-mode.js can find .nav-links.
 *
 * Runs immediately (not on DOMContentLoaded) — loaded at end of <body>.
 */
(function () {
  'use strict';

  // --------------- NAV ---------------
  var navHTML =
    // WCAG 2.4.1 (Bypass Blocks, Level A). Injected here rather than written
    // into each page so a new page cannot get the nav without the means to
    // skip it. Must come BEFORE the nav to be first in the tab order --
    // centers.html has 37 nav buttons ahead of its content.
    '<a class="skip-link" href="#main-content">Skip to main content</a>' +
    '<nav class="site-nav" aria-label="Site navigation">' +
      '<div class="nav-inner">' +
        '<a href="/" class="nav-brand">' +
          '<span class="nav-brand-icon" aria-hidden="true">' +
            '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M18 20L21.8243 16.1757C21.9368 16.0632 22 15.9106 22 15.7515V10.5C22 9.67157 21.3284 9 20.5 9C19.6716 9 19 9.67157 19 10.5V15"/><path d="M18 16L18.8581 15.1419C18.949 15.051 19 14.9278 19 14.7994C19 14.6159 18.8963 14.4482 18.7322 14.3661L18.2893 14.1447C17.5194 13.7597 16.5894 13.9106 15.9807 14.5193L15.0858 15.4142C14.7107 15.7893 14.5 16.298 14.5 16.8284V20"/><path d="M6 20L2.17574 16.1757C2.06321 16.0632 2 15.9106 2 15.7515V10.5C2 9.67157 2.67157 9 3.5 9C4.32843 9 5 9.67157 5 10.5V15"/><path d="M6 16L5.14187 15.1419C5.05103 15.051 5 14.9278 5 14.7994C5 14.6159 5.10366 14.4482 5.26776 14.3661L5.71067 14.1447C6.48064 13.7597 7.41059 13.9106 8.01931 14.5193L8.91421 15.4142C9.28929 15.7893 9.5 16.298 9.5 16.8284V20"/><path d="M13.6667 12H10.3333V9.66667H8V6.33333H10.3333V4H13.6667V6.33333H16V9.66667H13.6667V12Z"/></svg>' +
          '</span>' +
          '<span class="nav-brand-text">transplant.today</span>' +
        '</a>' +
        '<button class="nav-toggle" aria-label="Toggle navigation" aria-expanded="false"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg></button>' +
        '<div class="nav-links">' +
          '<div class="nav-dropdown">' +
            '<button class="nav-link nav-dropdown-trigger" aria-expanded="false" aria-haspopup="true">For Patients <span class="dropdown-arrow" aria-hidden="true">&#9662;</span></button>' +
            '<div class="nav-dropdown-menu" role="menu">' +
              '<a href="centers.html" class="nav-dropdown-item" role="menuitem">Centers</a>' +
              '<a href="compare.html" class="nav-dropdown-item" role="menuitem">Compare Centers</a>' +
              '<a href="organ-guides.html" class="nav-dropdown-item" role="menuitem">Organ Guides</a>' +
              '<a href="education.html" class="nav-dropdown-item" role="menuitem">Education</a>' +
              '<a href="faq.html" class="nav-dropdown-item" role="menuitem">FAQ</a>' +
              '<a href="checklist.html" class="nav-dropdown-item" role="menuitem">Checklist</a>' +
              '<a href="support.html" class="nav-dropdown-item" role="menuitem">Support</a>' +
              '<a href="advocacy.html" class="nav-dropdown-item" role="menuitem">Give Back</a>' +
            '</div>' +
          '</div>' +
          '<div class="nav-dropdown">' +
            '<button class="nav-link nav-dropdown-trigger" aria-expanded="false" aria-haspopup="true">For Professionals <span class="dropdown-arrow" aria-hidden="true">&#9662;</span></button>' +
            '<div class="nav-dropdown-menu" role="menu">' +
              '<a href="simulator.html" class="nav-dropdown-item" role="menuitem">Simulator</a>' +
              '<a href="scenarios.html" class="nav-dropdown-item" role="menuitem">Scenario Lab</a>' +
              '<a href="equity.html" class="nav-dropdown-item" role="menuitem">Equity Audit</a>' +
              '<a href="sensitivity.html" class="nav-dropdown-item" role="menuitem">Sensitivity</a>' +
              '<a href="explorer.html" class="nav-dropdown-item" role="menuitem">Explorer</a>' +
              '<a href="validation.html" class="nav-dropdown-item" role="menuitem">Model Diagnostics</a>' +
              '<a href="model-card.html" class="nav-dropdown-item" role="menuitem">Model Card</a>' +
              '<a href="docs-site/build/" class="nav-dropdown-item" role="menuitem" target="_blank" rel="noopener">Documentation</a>' +
              '<a href="docs-site/build/api-reference/simulate" class="nav-dropdown-item" role="menuitem" target="_blank" rel="noopener">API Reference</a>' +
            '</div>' +
          '</div>' +
        '</div>' +
      '</div>' +
    '</nav>';

  // --------------- FOOTER DISCLAIMER VARIANTS ---------------
  var disclaimers = {
    default:
      '<h3>Disclaimer</h3>' +
      '<p><strong>This tool is for educational and exploratory purposes only.</strong> transplant.today is not a medical device, does not provide medical advice, and cannot predict individual transplant outcomes.</p>' +
      '<p><strong>Scores are relative comparisons</strong> based on publicly available regional statistics. They are not clinical assessments.</p>' +
      '<p><strong>Not clinically validated.</strong> This tool has not undergone clinical validation and should not be used for individual medical decisions. Consult a transplant team for clinical guidance.</p>',

    simulator:
      '<h3>Disclaimer</h3>' +
      '<p><strong>This tool is for educational and exploratory purposes only.</strong> transplant.today is not a medical device, does not provide medical advice, and cannot predict individual transplant outcomes.</p>' +
      '<p><strong>What this tool cannot account for:</strong> HLA typing and crossmatch compatibility, specific disease etiology and comorbidities, your current functional status, individual OPO performance, or your relationship with specific transplant programs. While optional inputs for cPRA, MELD, and CAS (lung) adjust scoring, they are rough approximations and do not replace clinical allocation models. LAS, the pre-2023 lung score, is accepted only as a legacy input and mapped onto the CAS scale.</p>' +
      '<p><strong>Scores are relative comparisons</strong> based on publicly available regional statistics. They are not clinical assessments. A city scoring 85/100 does not mean you have an 85% chance of a successful transplant there.</p>' +
      '<p><strong>Some data is estimated or manually curated</strong> and may not reflect current conditions. Wait time estimates are derived from regional averages and may not match your individual circumstances.</p>' +
      '<p><strong>Not clinically validated.</strong> This tool has not undergone clinical validation and should not be used for individual medical decisions. Consult a transplant team for clinical guidance.</p>',

    advocacy:
      '<h3>Disclaimer</h3>' +
      '<p><strong>This tool is for educational and exploratory purposes only.</strong> transplant.today is not affiliated with any of the organizations listed on this page. Links are provided for informational purposes.</p>' +
      '<p><strong>Always verify information</strong> directly with the organization before taking action.</p>'
  };

  // --------------- FOOTER LINKS VARIANTS ---------------
  var footerLinks = {
    default:
      '<a href="simulator.html">Simulator</a>' +
      '<a href="docs-site/build/" target="_blank" rel="noopener">Documentation</a>',

    simulator:
      '<a href="/">Home</a>' +
      '<a href="docs-site/build/" target="_blank" rel="noopener">Documentation</a>'
  };

  function buildFooter(variant) {
    var disc = (disclaimers[variant] || disclaimers['default']).replace('<h3>Disclaimer</h3>', '');
    return (
      '<footer id="disclaimer-full" class="site-footer">' +
        '<div class="footer-inner">' +
          '<div class="footer-cols">' +
            '<div class="footer-col">' +
              '<div class="footer-brand-name">transplant.today</div>' +
              '<p class="footer-about">This is an open-source project built on public data. If you\'re a developer, researcher, or transplant advocate, we\'d love your help.</p>' +
              '<div class="footer-cta-row">' +
                '<a href="docs-site/build/api-reference/simulate" class="footer-cta-link" target="_blank" rel="noopener">Check out the API →</a>' +
                '<a href="mailto:contact@rivir.social" class="footer-cta-link">Get in touch →</a>' +
              '</div>' +
              '<p class="footer-affil">transplant.today is under active development. Not affiliated with UNOS, OPTN, any transplant center, or the University of Arizona. Contact: <a href="mailto:contact@rivir.social">contact@rivir.social</a></p>' +
            '</div>' +
            '<div class="footer-col footer-col-nav">' +
              '<div class="footer-col-head">For Patients</div>' +
              '<a href="centers.html">Centers</a>' +
              '<a href="compare.html">Compare</a>' +
              '<a href="organ-guides.html">Organ Guides</a>' +
              '<a href="faq.html">FAQ</a>' +
              '<div class="footer-col-head" style="margin-top:0.75rem">For Professionals</div>' +
              '<a href="simulator.html">Simulator</a>' +
              '<a href="scenarios.html">Scenario Lab</a>' +
              '<a href="equity.html">Equity Audit</a>' +
              '<a href="explorer.html">Explorer</a>' +
              '<a href="validation.html">Model Diagnostics</a>' +
              '<a href="model-card.html">Model Card</a>' +
              '<a href="docs-site/build/" target="_blank" rel="noopener">Documentation</a>' +
              '<a href="https://github.com/rivirside/TransPlan" target="_blank" rel="noopener">GitHub</a>' +
              '<a href="privacy.html">Privacy</a>' +
            '</div>' +
            '<div class="footer-col footer-col-legal">' +
              '<div class="footer-col-head">Disclaimer</div>' +
              disc +
            '</div>' +
          '</div>' +
        '</div>' +
      '</footer>'
    );
  }

  // --------------- ACTIVE LINK DETECTION ---------------
  function markActiveLink(navEl) {
    var path = window.location.pathname;
    // Normalize: strip leading slash, handle index
    var page = path.replace(/^\//, '').replace(/^TransPlan\//, '') || 'index.html';
    if (page === '' || page === '/') page = 'index.html';

    // Map of nav-link hrefs to their normalized page
    var navLinks = navEl.querySelectorAll('.nav-link[href]');
    navLinks.forEach(function (link) {
      var href = link.getAttribute('href');
      if (!href || href === '#' || link.classList.contains('nav-dropdown-trigger')) return;
      if (href === '/' && (page === 'index.html' || page === '')) {
        link.classList.add('nav-link--active');
      } else if (href !== '/' && page === href) {
        link.classList.add('nav-link--active');
      }
    });

    // Dropdown items
    var dropdownItems = navEl.querySelectorAll('.nav-dropdown-item[href]');
    dropdownItems.forEach(function (item) {
      var href = item.getAttribute('href');
      if (page === href) {
        item.classList.add('active');
      }
    });
  }

  // --------------- INJECT ---------------
  var navPlaceholder = document.getElementById('nav-placeholder');
  if (navPlaceholder) {
    navPlaceholder.outerHTML = navHTML;
    markActiveLink(document.querySelector('.site-nav'));
  }

  var footerPlaceholder = document.getElementById('footer-placeholder');
  if (footerPlaceholder) {
    var variant = footerPlaceholder.getAttribute('data-footer-variant') || 'default';
    footerPlaceholder.outerHTML = buildFooter(variant);
  }

  // --------------- DROPDOWN MUTUAL EXCLUSION (F-20) ---------------
  // The CSS opens a dropdown menu on hover OR when its trigger has
  // aria-expanded="true" (toggled by dark-mode.js, which does not close
  // the sibling dropdown). Without this, a click-opened menu can stay
  // open underneath a hovered sibling and the two overlap. Opening or
  // hovering one dropdown now closes the other.
  var navDropdowns = document.querySelectorAll('.nav-dropdown');
  navDropdowns.forEach(function (dd) {
    function closeOtherDropdowns() {
      navDropdowns.forEach(function (other) {
        if (other === dd) return;
        var t = other.querySelector('.nav-dropdown-trigger');
        if (t) t.setAttribute('aria-expanded', 'false');
      });
    }
    dd.addEventListener('mouseenter', closeOtherDropdowns);
    var trigger = dd.querySelector('.nav-dropdown-trigger');
    if (trigger) trigger.addEventListener('click', closeOtherDropdowns);
  });

  // Dispatch event so dark-mode.js can find .nav-links
  document.dispatchEvent(new Event('nav-ready'));
})();
