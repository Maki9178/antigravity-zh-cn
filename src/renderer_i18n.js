/**
 * Antigravity 2.0 renderer localization for the sandboxed Electron preload.
 * The factory can also be loaded as a CommonJS module for offline tests.
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.__AG_ZH_I18N__ = factory();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const STORAGE_ENABLED_KEY = 'ag_zh_cn_enabled';
  const STORAGE_DEBUG_KEY = 'ag_zh_cn_debug';
  const DEFAULT_ATTRIBUTES = ['placeholder', 'aria-label', 'title'];
  const PLACEHOLDER_ATTRIBUTES = ['placeholder', 'data-placeholder', 'aria-placeholder'];
  const LABEL_ATTRIBUTES = new Set([...DEFAULT_ATTRIBUTES, ...PLACEHOLDER_ATTRIBUTES, 'aria-description', 'alt', 'data-tooltip']);
  const DEFAULT_ROLES = ['textbox', 'code'];
  const SKIP_TAGS = new Set([
    'SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'CODE', 'PRE', 'KBD', 'SAMP',
    'TEXTAREA', 'TITLE', 'OPTION', 'SVG', 'PATH', 'CANVAS', 'IFRAME', 'WEBVIEW',
  ]);
  const CJK = /[\u3400-\u9fff]/;

  function strings(value, fallback = []) {
    return Array.isArray(value) ? value.filter((item) => typeof item === 'string' && item.trim()) : fallback;
  }

  function compileDictionary(rawDict, selectorProbe) {
    const exact = new Map(
      Object.entries(rawDict?.exact || {}).filter(([key, value]) => key && typeof value === 'string')
    );
    const patterns = [];
    for (const item of Array.isArray(rawDict?.patterns) ? rawDict.patterns : []) {
      if (!item || typeof item.pattern !== 'string' || typeof item.replace !== 'string') continue;
      try {
        patterns.push({
          regex: new RegExp(item.pattern),
          replace: item.replace,
          maxLength: Number.isFinite(item.maxLength) ? item.maxLength : 120,
          allowMixedLanguage: item.allowMixedLanguage === true,
        });
      } catch (_err) {
        // A malformed user rule must not suppress the bundled rules.
      }
    }

    const protectedSelectors = strings(rawDict?.protectedSelectors).filter((selector) => {
      if (typeof selectorProbe?.matches !== 'function') return true;
      try {
        selectorProbe.matches(selector);
        return true;
      } catch (_err) {
        return false;
      }
    });
    const translatableAttributes = new Set(
      strings(rawDict?.translatableAttributes, DEFAULT_ATTRIBUTES).filter((name) => LABEL_ATTRIBUTES.has(name))
    );
    const protectionAttributes = new Set(['class', 'id', 'role', 'contenteditable']);
    for (const selector of protectedSelectors) {
      for (const match of selector.matchAll(/\[\s*([\w-]+)/g)) {
        protectionAttributes.add(match[1].toLowerCase());
      }
    }

    return {
      exact,
      patterns,
      protectedSelectors,
      protectedSelectorJoined: protectedSelectors.join(','),
      protectedRoles: new Set([...DEFAULT_ROLES, ...strings(rawDict?.protectedRoles)]),
      translatableAttributes,
      protectionAttributes,
      editablePlaceholderKeys: new Set(strings(rawDict?.editablePlaceholderKeys)),
    };
  }

  function mergeDictionaries(baseDict, overrideDict) {
    if (!overrideDict || typeof overrideDict !== 'object') return baseDict;
    return {
      meta: { ...baseDict.meta, ...overrideDict.meta },
      exact: { ...baseDict.exact, ...overrideDict.exact },
      patterns: [
        ...(Array.isArray(overrideDict.patterns) ? overrideDict.patterns : []),
        ...(Array.isArray(baseDict.patterns) ? baseDict.patterns : []),
      ],
      protectedSelectors: [...new Set([
        ...strings(baseDict.protectedSelectors), ...strings(overrideDict.protectedSelectors),
      ])],
      protectedRoles: [...new Set([...strings(baseDict.protectedRoles), ...strings(overrideDict.protectedRoles)])],
      editablePlaceholderKeys: baseDict.editablePlaceholderKeys,
      translatableAttributes: strings(overrideDict.translatableAttributes,
        strings(baseDict.translatableAttributes, DEFAULT_ATTRIBUTES)),
    };
  }

  function looksLikePath(text) {
    return /(?:^|[\s("'\x60])(?:[a-z][\w+.-]*:\/\/|www\.|[a-z]:[\\/]|\\\\|\/{1,2}[^\s/]|~[\\/]|\.{1,2}[\\/]|[^\s/\\:]+[\\/][^\s/\\])/i.test(text)
      || /^(?:\.[\w.-]+|[^\s/\\]+\.[a-z][a-z0-9_-]{0,9})$/i.test(text);
  }

  function translateString(original, compiled) {
    if (typeof original !== 'string') return null;
    const core = original.trim();
    if (!core) return null;

    const hasCjk = CJK.test(core);
    let translated = hasCjk ? undefined : compiled.exact.get(core);
    if (translated === undefined && core.length <= 160 && !looksLikePath(core)) {
      for (const rule of compiled.patterns) {
        if ((!hasCjk || rule.allowMixedLanguage) && core.length <= rule.maxLength && rule.regex.test(core)) {
          translated = core.replace(rule.regex, rule.replace);
          break;
        }
      }
    }
    if (translated === undefined || translated === core) return null;

    const offset = original.length - original.trimStart().length;
    return original.slice(0, offset) + translated + original.slice(offset + core.length);
  }

  function matchesProtection(el, compiled) {
    if (!compiled.protectedSelectorJoined || typeof el.matches !== 'function') return false;
    try {
      return el.matches(compiled.protectedSelectorJoined);
    } catch (_err) {
      return compiled.protectedSelectors.some((selector) => {
        try {
          return el.matches(selector);
        } catch (_invalidSelector) {
          return false;
        }
      });
    }
  }

  function isProtectedElement(el, compiled, inputLabel = false) {
    const editable = el.getAttribute('contenteditable');
    const role = el.getAttribute('role')?.trim().split(/\s+/)[0];
    if (el.isContentEditable || (editable !== null && /^(?:|true|plaintext-only)$/i.test(editable))) return true;
    if (!inputLabel && (SKIP_TAGS.has(el.tagName.toUpperCase()) || compiled.protectedRoles.has(role))) return true;
    if (inputLabel && role && role !== 'textbox' && compiled.protectedRoles.has(role)) return true;
    return matchesProtection(el, compiled);
  }

  function isElementProtected(el, compiled) {
    for (let current = el; current?.nodeType === 1; current = current.parentElement) {
      if (isProtectedElement(current, compiled)) return true;
    }
    return false;
  }

  function createI18nController(options) {
    const doc = options.document;
    const win = options.window || doc?.defaultView || globalThis;
    let rawDict = options.dictionary || {};
    let compiled = compileDictionary(rawDict, doc?.documentElement);
    const textState = new WeakMap();
    const attributeState = new WeakMap();
    const untranslated = new Set();
    const pendingRoots = new Set();
    let titleState;
    let observer;
    let frame = null;
    let started = false;
    let enabled = true;
    let debug = false;

    try {
      enabled = !['0', 'false'].includes(win.localStorage?.getItem(STORAGE_ENABLED_KEY));
      debug = win.localStorage?.getItem(STORAGE_DEBUG_KEY) === '1';
    } catch (_err) {}

    const requestFrame = win.requestAnimationFrame?.bind(win) || ((callback) => setTimeout(callback, 16));
    const cancelFrame = win.cancelAnimationFrame?.bind(win) || ((frameId) => clearTimeout(frameId));

    function applyValue(current, state, eligible, write) {
      if (current === null) return undefined;
      const original = state && current === state.translated ? state.original : current;
      const translated = enabled && eligible ? translateString(original, compiled) : null;
      const next = translated ?? original;
      if (current !== next) write(next);
      if (translated !== null) return { original, translated };

      if (enabled && eligible && debug && untranslated.size < 500) {
        const label = original.trim();
        if (label.length >= 2 && label.length <= 60 && /[A-Za-z]/.test(label)
          && !CJK.test(label) && !looksLikePath(label) && !compiled.exact.has(label)) {
          untranslated.add(label);
        }
      }
      return undefined;
    }

    function applyText(node, protectedContent) {
      const next = applyValue(node.nodeValue, textState.get(node), !protectedContent,
        (value) => { node.nodeValue = value; });
      if (next) textState.set(node, next);
      else textState.delete(node);
    }

    function applyAttributes(element, eligible, editable) {
      const state = attributeState.get(element);
      const attributes = state
        ? new Set([...compiled.translatableAttributes, ...state.keys()])
        : compiled.translatableAttributes;
      let nextState = state;
      for (const name of attributes) {
        const current = element.getAttribute(name);
        const previous = state?.get(name);
        const original = current === previous?.translated ? previous.original : current;
        const editorHint = editable && PLACEHOLDER_ATTRIBUTES.includes(name)
          && compiled.editablePlaceholderKeys.has(original?.trim());
        const next = applyValue(current, previous, (eligible || editorHint) && compiled.translatableAttributes.has(name),
          (value) => element.setAttribute(name, value));
        if (next) {
          nextState ||= new Map();
          nextState.set(name, next);
        } else {
          nextState?.delete(name);
        }
      }
      if (nextState?.size) attributeState.set(element, nextState);
      else attributeState.delete(element);
    }

    function applyTitle() {
      titleState = applyValue(doc.title, titleState, true, (value) => { doc.title = value; });
    }

    function scanRoot(root) {
      if (!root || !doc) return;
      if (root === doc || root === doc.documentElement || root === doc.body || doc.head?.contains(root)) {
        applyTitle();
      }
      if (root === doc) root = doc.body || doc.documentElement;
      if (!root) return;

      const stack = [[root, isElementProtected(root.parentElement, compiled)]];
      while (stack.length) {
        const [node, ancestorProtected] = stack.pop();
        if (node.nodeType === 3) {
          if (!ancestorProtected || textState.has(node)) applyText(node, ancestorProtected);
          continue;
        }
        if (node.nodeType !== 1) continue;

        const protectedContent = ancestorProtected || isProtectedElement(node, compiled);
        const input = node.tagName === 'INPUT' || node.tagName === 'TEXTAREA';
        const eligible = input ? !ancestorProtected && !isProtectedElement(node, compiled, true) : !protectedContent;
        const editable = protectedContent && node.isContentEditable
          && PLACEHOLDER_ATTRIBUTES.some((name) => node.getAttribute(name) !== null);
        if (eligible || editable || attributeState.has(node)) applyAttributes(node, eligible, editable);
        for (let index = node.childNodes.length - 1; index >= 0; index--) {
          stack.push([node.childNodes[index], protectedContent]);
        }
      }
    }

    function scheduleScan(node) {
      pendingRoots.add(node);
      if (frame !== null) return;
      frame = requestFrame(() => {
        frame = null;
        const roots = new Set(pendingRoots);
        pendingRoots.clear();
        for (const root of roots) {
          if (root !== doc && !doc.contains(root)) continue;
          let ancestor = root.parentNode;
          while (ancestor && !roots.has(ancestor)) ancestor = ancestor.parentNode;
          if (!ancestor) scanRoot(root);
        }
      });
    }

    function onMutations(mutations) {
      for (const mutation of mutations) {
        const { target } = mutation;
        if (doc.head?.contains(target)) {
          if (doc.title !== titleState?.translated) scheduleScan(doc.head);
          continue;
        }

        if (mutation.type === 'characterData') {
          if (target.nodeValue !== textState.get(target)?.translated) scheduleScan(target);
        } else if (mutation.type === 'attributes') {
          const name = mutation.attributeName;
          if (compiled.protectionAttributes.has(name)) {
            scheduleScan(target);
          } else if (target.getAttribute(name) !== attributeState.get(target)?.get(name)?.translated) {
            scheduleScan(target);
          }
        } else if (mutation.type === 'childList') {
          for (const node of mutation.addedNodes) scheduleScan(node);
        }
      }
    }

    function observe() {
      observer?.observe(doc.documentElement, {
        childList: true,
        subtree: true,
        characterData: true,
        attributes: true,
        attributeFilter: [...new Set([...compiled.translatableAttributes, ...compiled.protectionAttributes])],
      });
    }

    function boot() {
      scanRoot(doc);
      if (typeof win.MutationObserver === 'function' && doc.documentElement) {
        observer = new win.MutationObserver(onMutations);
        observe();
      }
    }

    function onKeydown(event) {
      const isL = String(event.key).toLowerCase() === 'l' || event.code === 'KeyL';
      if (!event.repeat && (event.ctrlKey || event.metaKey) && event.altKey && event.shiftKey && isL) {
        toggle();
      }
    }

    function start() {
      if (!doc || started) return;
      started = true;
      if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', boot, { once: true });
      else boot();
      win.addEventListener?.('keydown', onKeydown, true);
    }

    function setEnabled(nextEnabled) {
      enabled = Boolean(nextEnabled);
      try {
        win.localStorage?.setItem(STORAGE_ENABLED_KEY, enabled ? '1' : '0');
      } catch (_err) {}
      scanRoot(doc);
      return enabled;
    }

    function toggle() {
      return setEnabled(!enabled);
    }

    function updateDictionary(overrideDict) {
      rawDict = mergeDictionaries(rawDict, overrideDict);
      compiled = compileDictionary(rawDict, doc?.documentElement);
      observe();
      scanRoot(doc);
    }

    function stop() {
      started = false;
      doc?.removeEventListener('DOMContentLoaded', boot);
      win.removeEventListener?.('keydown', onKeydown, true);
      observer?.disconnect();
      observer = null;
      if (frame !== null) cancelFrame(frame);
      frame = null;
      pendingRoots.clear();
    }

    return {
      start,
      stop,
      scanRoot,
      setEnabled,
      toggle,
      isEnabled: () => enabled,
      updateDictionary,
      getUntranslated: () => [...untranslated].sort(),
    };
  }

  return { compileDictionary, mergeDictionaries, translateString, isElementProtected, createI18nController };
});
