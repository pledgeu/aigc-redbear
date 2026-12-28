/**
 * Keeps the rendered page in the selected language by translating text nodes
 * and descriptive attributes as the application renders them.
 */
import type { Translator } from "./translator";

export interface DomLocalizer {
  /** Switches language; `null` restores the original Chinese text. */
  setTranslator(translator: Translator | null): void;
  start(): void;
}

const TRANSLATED_ATTRIBUTES = [
  "aria-label",
  "alt",
  "placeholder",
  "title",
  "data-tooltip",
  "data-label",
  "data-placeholder",
] as const;
const SKIPPED = "[data-i18n-skip],script,style,noscript";
/**
 * Text a person is editing must reach the application unchanged. Editors that
 * are switched to read-only keep the attribute, and are read again once enabled.
 */
const EDITABLE = "textarea,[contenteditable]";
const SKIPPED_TEXT = `${SKIPPED},code,pre,${EDITABLE}`;
const TEXT_NODE = 3;
const ELEMENT_NODE = 1;

export function createDomLocalizer(document: Document): DomLocalizer {
  const view = document.defaultView!;
  const originalText = new WeakMap<Text, string>();
  const renderedText = new WeakMap<Text, string>();
  const originalAttributes = new WeakMap<Element, Map<string, string>>();
  const renderedAttributes = new WeakMap<Element, Map<string, string>>();
  let translator: Translator | null = null;
  let sourceTitle = document.title;
  let renderedTitle = sourceTitle;
  let started = false;

  const translate = (source: string) => translator?.translate(source) ?? source;

  function localizeTitle() {
    const current = document.title;
    if (current !== renderedTitle) sourceTitle = current;
    renderedTitle = translate(sourceTitle);
    if (current !== renderedTitle) document.title = renderedTitle;
  }

  function localizeText(node: Text) {
    const parent = node.parentElement;
    if (!parent || parent.closest(SKIPPED_TEXT)) return;
    // An option without a value submits its text; pin the original first.
    if (parent.localName === "option" && !parent.hasAttribute("value"))
      parent.setAttribute("value", (parent as HTMLOptionElement).value);
    const current = node.data;
    // The application rendered new text when it differs from what was written here.
    if (!originalText.has(node) || current !== renderedText.get(node))
      originalText.set(node, current);
    const translated = translate(originalText.get(node)!);
    renderedText.set(node, translated);
    if (current !== translated) node.data = translated;
  }

  function localizeAttributes(element: Element) {
    if (element.closest(SKIPPED)) return;
    // Editors re-render their content when it is modified from outside.
    const editor = element.closest(EDITABLE);
    if (editor && editor !== element) return;
    let originals = originalAttributes.get(element);
    let rendered = renderedAttributes.get(element);
    for (const attribute of TRANSLATED_ATTRIBUTES) {
      const current = element.getAttribute(attribute);
      if (current === null) continue;
      if (!originals) {
        originals = new Map();
        rendered = new Map();
        originalAttributes.set(element, originals);
        renderedAttributes.set(element, rendered);
      }
      if (!originals.has(attribute) || current !== rendered!.get(attribute))
        originals.set(attribute, current);
      const translated = translate(originals.get(attribute)!);
      rendered!.set(attribute, translated);
      if (current !== translated) element.setAttribute(attribute, translated);
    }
  }

  function localizeSubtree(root: Node) {
    if (root.nodeType === TEXT_NODE) return localizeText(root as Text);
    if (root.nodeType === ELEMENT_NODE) localizeAttributes(root as Element);
    else if (root !== document && root.nodeType !== 11) return;
    const walker = document.createTreeWalker(root, 0x1 | 0x4);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      if (node.nodeType === TEXT_NODE) localizeText(node as Text);
      else localizeAttributes(node as Element);
    }
  }

  /**
   * Vue re-inserts static markup by cloning nodes it rendered earlier. A copy
   * of translated text must keep its Chinese original, or it could never be
   * shown in another language.
   */
  let translatedOnce = false;
  function inheritOriginals(source: Node, copy: Node) {
    if (source.nodeType === TEXT_NODE) {
      const original = originalText.get(source as Text);
      if (original === undefined) return;
      originalText.set(copy as Text, original);
      renderedText.set(copy as Text, renderedText.get(source as Text)!);
      return;
    }
    if (source.nodeType === ELEMENT_NODE) {
      const originals = originalAttributes.get(source as Element);
      if (originals) {
        originalAttributes.set(copy as Element, new Map(originals));
        renderedAttributes.set(
          copy as Element,
          new Map(renderedAttributes.get(source as Element)),
        );
      }
    }
    let sourceChild = source.firstChild;
    let copyChild = copy.firstChild;
    while (sourceChild && copyChild) {
      inheritOriginals(sourceChild, copyChild);
      sourceChild = sourceChild.nextSibling;
      copyChild = copyChild.nextSibling;
    }
  }
  const nativeCloneNode = view.Node.prototype.cloneNode;
  view.Node.prototype.cloneNode = function cloneNode(
    this: Node,
    deep?: boolean,
  ) {
    const copy = nativeCloneNode.call(this, deep);
    if (translatedOnce) inheritOriginals(this, copy);
    return copy;
  };

  const observer = new view.MutationObserver((mutations) => {
    for (const mutation of mutations) {
      if (mutation.type === "characterData") {
        if (mutation.target.nodeType === TEXT_NODE)
          localizeText(mutation.target as Text);
      } else if (mutation.type === "childList") {
        mutation.addedNodes.forEach(localizeSubtree);
      } else if (mutation.target.nodeType === ELEMENT_NODE) {
        localizeAttributes(mutation.target as Element);
      }
    }
  });
  const titleObserver = new view.MutationObserver(localizeTitle);

  function start() {
    if (started || !document.body) return;
    started = true;
    localizeTitle();
    localizeSubtree(document.body);
    observer.observe(document.body, {
      childList: true,
      subtree: true,
      characterData: true,
      attributes: true,
      attributeFilter: [...TRANSLATED_ATTRIBUTES],
    });
    if (document.head)
      titleObserver.observe(document.head, {
        childList: true,
        subtree: true,
        characterData: true,
      });
  }

  return {
    start,
    setTranslator(next) {
      translator = next;
      if (next) translatedOnce = true;
      if (!started) return;
      localizeTitle();
      localizeSubtree(document.body);
    },
  };
}
