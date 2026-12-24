/* The accessibility menu of the header (partials/wiki-a11y.html) and wide tables.

   Settings: a text size (one of data-text-sizes, in percent) and on/off switches (the names in
   data-toggles). They are kept per browser under the data-storage-key key of localStorage and
   applied to <html> as soon as this script runs in <head>, so a saved choice never flashes:
   the text size as the custom property --wiki-a11y-scale, each switch that is on as the class
   wiki-a11y-<name>. style.css does the rest. Without storage the page works; the choice then
   lasts until the page changes.

   The menu is a disclosure: a real button with aria-expanded opens and closes it; Esc closes it
   and returns the focus to the button; a click outside it, or the focus leaving it, closes it.

   A table wider than its box scrolls inside it: it takes the focus, so the arrow keys scroll it. */
(function () {
  "use strict";
  var script = document.currentScript;
  var key = script.dataset.storageKey;
  var sizes = JSON.parse(script.dataset.textSizes);
  var toggles = JSON.parse(script.dataset.toggles);
  var root = document.documentElement;
  var settings = load();

  function load() {
    try {
      var saved = JSON.parse(window.localStorage.getItem(key) || "{}");
      return saved && typeof saved === "object" ? saved : {};
    } catch (error) {
      return {}; // storage unavailable or unreadable: the defaults
    }
  }

  function save() {
    try {
      window.localStorage.setItem(key, JSON.stringify(settings));
    } catch (error) {
      /* storage unavailable: the choice lasts until the page changes */
    }
  }

  function each(selector, action) {
    document.querySelectorAll(selector).forEach(action);
  }

  function sizeIndex() {
    var index = sizes.indexOf(settings.size);
    return index < 0 ? 0 : index;
  }

  function focusableTables() {
    each(".body table", function (wrap) {
      if (wrap.scrollWidth > wrap.clientWidth) wrap.setAttribute("tabindex", "0");
      else wrap.removeAttribute("tabindex");
    });
  }

  // The settings on <html>, and the menu's buttons telling them.
  function apply() {
    var index = sizeIndex();
    if (index === 0) root.style.removeProperty("--wiki-a11y-scale");
    else root.style.setProperty("--wiki-a11y-scale", String(sizes[index] / sizes[0]));
    toggles.forEach(function (name) {
      root.classList.toggle("wiki-a11y-" + name, settings[name] === true);
    });
    each("[data-wiki-a11y-toggle]", function (button) {
      button.setAttribute("aria-pressed", settings[button.dataset.wikiA11yToggle] === true ? "true" : "false");
    });
    each(".wiki-a11y__size-value", function (output) {
      output.textContent = sizes[index] + "%";
    });
    each("[data-wiki-a11y-size]", function (button) {
      var stuck = Number(button.dataset.wikiA11ySize) > 0 ? index === sizes.length - 1 : index === 0;
      button.setAttribute("aria-disabled", stuck ? "true" : "false");
    });
    focusableTables();
  }

  function change(option) {
    if (option.dataset.wikiA11ySize !== undefined) {
      var step = Number(option.dataset.wikiA11ySize);
      settings.size = sizes[step === 0 ? 0 : Math.min(sizes.length - 1, Math.max(0, sizeIndex() + step))];
    } else if (option.dataset.wikiA11yToggle !== undefined) {
      var name = option.dataset.wikiA11yToggle;
      settings[name] = settings[name] !== true;
    } else {
      settings = {}; // "reset everything"
    }
    save();
    apply();
  }

  function isOpen(menu) {
    return !menu.querySelector(".wiki-a11y__menu").hidden;
  }

  function setOpen(menu, open, focusButton) {
    var button = menu.querySelector(".wiki-a11y__button");
    menu.querySelector(".wiki-a11y__menu").hidden = !open;
    button.setAttribute("aria-expanded", open ? "true" : "false");
    if (focusButton) button.focus();
  }

  root.classList.add("wiki-js");
  apply();

  document.addEventListener("click", function (event) {
    var menu = event.target.closest(".wiki-a11y");
    each(".wiki-a11y", function (other) {
      if (other !== menu && isOpen(other)) setOpen(other, false, false); // a click outside
    });
    if (!menu) return;
    if (event.target.closest(".wiki-a11y__button")) {
      setOpen(menu, !isOpen(menu), false);
    } else if (event.target.closest(".wiki-a11y__close")) {
      setOpen(menu, false, true);
    } else {
      var option = event.target.closest("button.wiki-a11y__option");
      if (option && option.getAttribute("aria-disabled") !== "true") change(option);
    }
  });

  document.addEventListener("keydown", function (event) {
    var menu = event.target instanceof Element && event.target.closest(".wiki-a11y");
    if (event.key !== "Escape" || !menu || !isOpen(menu)) return;
    setOpen(menu, false, true);
    event.stopPropagation();
  });

  document.addEventListener("focusout", function (event) {
    var menu = event.target instanceof Element && event.target.closest(".wiki-a11y");
    if (menu && event.relatedTarget && !menu.contains(event.relatedTarget)) setOpen(menu, false, false);
  });

  window.addEventListener("resize", focusableTables);

  // Another tab changed the settings.
  window.addEventListener("storage", function (event) {
    if (event.key !== key) return;
    settings = load();
    apply();
  });

  document.addEventListener("DOMContentLoaded", apply); // the menu exists once the body is parsed
})();
