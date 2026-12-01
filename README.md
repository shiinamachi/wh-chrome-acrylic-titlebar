# Chrome Acrylic Titlebar symbol cache

Generated data for the [Chrome Acrylic Titlebar](https://github.com/shiinamachi/wh-chrome-acrylic-titlebar)
Windhawk mod. Don't edit this branch by hand: the `Symbol cache` workflow on
`main` writes it.

- `<namespace>/pdb_<PDB ID>.txt`: the addresses of the mod's symbols in one
  `chrome.dll` build, in the format of Windhawk's online symbol cache. The mod
  reads them through `onlineCacheUrl` instead of downloading Chrome's PDB.
  A namespace (`s1`, `s2`, ...) is one version of the mod's symbol list.
- `index.json`: the Chrome versions that were processed, with their PDB ID.

The files are made from Google's official Chrome installers and Chromium's
symbol server. See `docs/symbol-cache-design.md` on `main` for how they are
built and checked.
