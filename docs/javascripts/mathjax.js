window.MathJax = {
  tex: {
    // pymdownx.arithmatex `generic: true` emits \(...\) inline and \[...\] block
    // delimiters (NOT $...$). MathJax must match those or it finds nothing to typeset.
    inlineMath: [["\\(", "\\)"]],
    displayMath: [["\\[", "\\]"]],
    processEscapes: true,
    processEnvironments: true,
  },
  options: {
    ignoreHtmlClass: ".*|",
    processHtmlClass: "arithmatex",
  },
};

document$.subscribe(() => {
  MathJax.startup.output.clearCache();
  MathJax.typesetClear();
  MathJax.texReset();
  MathJax.typesetPromise();
});
