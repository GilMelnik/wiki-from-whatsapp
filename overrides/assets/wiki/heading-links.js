/* Copy-link icons of the section headings.
   Every heading of a page's text ends in the link python-markdown's toc writes
   (<a class="headerlink" href="#anchor">, named by site.heading_links.label); wiki.css draws
   it as an icon. Following it moves the address bar to the section, as any link does; this
   script also copies the full address of the section and says so in the status line
   (.wiki-copy-status, role="status": read out by screen readers, focus stays where it is).
   When the browser refuses the clipboard the status line says the link is in the address
   bar. The messages and how long they stay come from the data-* attributes of this script
   tag (config.json, site.heading_links). */
(function () {
  "use strict";
  var settings = document.currentScript.dataset;
  var shown = Number(settings.seconds) * 1000;
  var timer;

  function say(text) {
    var status = document.querySelector(".wiki-copy-status");
    if (!status) return;
    window.clearTimeout(timer);
    status.textContent = "";
    // Emptied first and filled a moment later, so copying twice is announced twice.
    timer = window.setTimeout(function () {
      status.textContent = text;
      timer = window.setTimeout(function () {
        status.textContent = "";
      }, shown);
    }, 100);
  }

  function copy(url) {
    if (!window.isSecureContext || !navigator.clipboard) {
      return Promise.reject(new Error("no clipboard here"));
    }
    return navigator.clipboard.writeText(url);
  }

  // One listener on the document, so it also serves pages that arrive with instant navigation.
  document.addEventListener("click", function (event) {
    var link = event.target.closest(".md-typeset .headerlink");
    if (!link) return;
    // Going to the section takes the focus away from the link (the browser's own step, after
    // this listener); a keyboard reader gets it back, so the focus stays where it was.
    if (document.activeElement === link) {
      window.setTimeout(function () {
        link.focus({ preventScroll: true });
      }, 0);
    }
    copy(link.href).then(
      function () {
        say(settings.copied);
      },
      function () {
        say(settings.failed);
      }
    );
  });
})();
