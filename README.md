# Chrome Acrylic Titlebar

Lets the Windows 11 Acrylic effect show through the top of Google Chrome.
The tab strip and the toolbar become see-through and blurred, like the rest of
a Windows 11 style desktop, while web pages stay exactly as they are.

![Chrome with Chrome Acrylic Titlebar](https://raw.githubusercontent.com/shiinamachi/wh-chrome-acrylic-titlebar/refs/heads/main/images/chrome-normal.webp)

Incognito windows get a darker tint, so you can still tell them apart:

![An incognito window with Chrome Acrylic Titlebar](https://raw.githubusercontent.com/shiinamachi/wh-chrome-acrylic-titlebar/refs/heads/main/images/chrome-incognito.webp)

## Requirements

- Windows 11 22H2 or later, with **Transparency effects** turned on
  (Settings > Personalization > Colors).
- Google Chrome, 64-bit. The symbol cache covers the Stable and Beta
  channels; for other channels, see "If the effect doesn't appear" below.
  Tested with Chrome 158 and 159.
- [Helium](https://github.com/imputnet/helium-windows), 64-bit, also works:
  the symbol cache covers its releases too.

## Getting started

1. Enable the mod.
2. Fully exit Chrome, including any instance running in the background, and
   start it again. The effect is applied.

To find the parts of Chrome it changes, the mod needs to know where they are in
your exact Chrome build. When Chrome starts, or when you enable the mod while
Chrome is running, Windhawk downloads a small file (a few KB) with these
locations from the mod's
[symbol cache](https://github.com/shiinamachi/wh-chrome-acrylic-titlebar/tree/symbol-cache)
on GitHub, once for each Chrome build. The cache is run by the mod's author,
not by Windhawk or Google. It is made from Google's official Chrome builds and
debug symbols, and new Chrome releases are usually added within an hour.
Helium builds are made from Helium's GitHub releases and the debug symbols
its build publishes, and are added the same way.

If the download takes more than 4 seconds, Chrome starts without the effect;
it's applied the next time you start Chrome.

### If the effect doesn't appear

Chrome then works as usual, just without the effect. This happens when your
Chrome build isn't in the cache:

- for a short time after a Chrome or Helium update;
- for the Extended Stable, Dev and Canary channels.

To use the mod with these Chrome builds, turn on **Download symbols from
Google as a fallback**. Windhawk then downloads Chrome's full debug symbols
from Google when the cache doesn't have your build: about 1.1 GB, taking about
6 GB on disk for each Chrome version. Chrome starts without the effect until
the download is done, which can take several minutes; the effect is applied
the next time you start Chrome after that. Google doesn't have Helium's
symbols, so for Helium, wait until its build is added to the cache.

After a failed attempt, Windhawk waits up to 4 hours before trying again. To
try again right away, disable and enable the mod in Windhawk, then restart
Chrome.

### Upgrading from version 1.0

Version 1.0 downloaded Chrome's debug symbols instead, about 6 GB on disk for
each Chrome version. Unless you turn on the fallback above, they're no
longer needed: you can delete the
`chrome.dll.pdb` folder in Windhawk's Symbols folder
(`C:\ProgramData\Windhawk\Engine\Symbols` for a regular install).

If you turned off "Download symbols from Google" in version 1.0, the new "Use
the online symbol cache" setting stays off. Turn it on to use the cache.

## Settings

### Backdrop

Default: Acrylic

The Windows effect shown behind the tab strip. Applies right away.

- **Acrylic**: a strong blur of whatever is behind the window.
- **Mica Alt**: a darker, subtle tint taken from your wallpaper.
- **Mica**: a lighter, subtle tint taken from your wallpaper.

### Transparent inactive tabs

Default: on

Tabs you're not viewing don't get a background of their own, so the effect
shows behind them too. The current tab and the tab under the mouse are still
highlighted. Applies right away.

### Transparent toolbar

Default: on

Extends the effect to the row with the address bar and to the bookmarks bar.
With vertical tabs, this includes the space around the minimize, maximize and
close buttons. Turn it off to keep that row solid. Applies right away.

### Translucent controls

Default: on

Restyles the controls on top of the effect:

- the address bar becomes translucent, and its site info icon sits on it
  without a separate background;
- the current tab is shown as a soft, light rounded highlight;
- the lines between tabs and the divider next to your profile picture are
  hidden;
- the tab search and new tab buttons only show a background while you hover
  them;
- the "Incognito" label gets the same soft highlight as the current tab.

While you type in the address bar, it stays solid so it matches the list of
suggestions below it. Restart Chrome to apply.

### Incognito tint

Default: on

Adds a dark tint behind the tab strip and toolbar of incognito windows.

### Installed web apps

Default: off

Also shows the effect in installed web apps (PWAs). Most of them have a title
bar in their own color, and Chrome picks black or white title text to stand
out against that color. The effect replaces the color, so the text can become
hard to read. When this is off, installed web apps keep their own title bar.
Applies to web app windows opened after the change.

Web apps that show tabs still get the tab changes from the settings above,
such as the soft highlight for the current tab.

### Hide duplicate Windows caption buttons

Default: on

Once the tab strip is see-through, Windows' own minimize, maximize and close
buttons would show up behind Chrome's. This hides them. As a side effect, the
Alt+Space window menu may not open in Chrome windows.

### Use the online symbol cache

Default: on

Lets Windhawk download the file for your Chrome build from the mod's symbol
cache on GitHub (`raw.githubusercontent.com`). GitHub sees your IP address and
which Chrome build you use. If you turn it off, the mod only works with Chrome
builds it already worked with, unless the fallback below is on. Restart Chrome
to apply.

### Download symbols from Google as a fallback

Default: off

When your Chrome build isn't in the symbol cache, or the cache is turned off,
lets Windhawk download Chrome's full debug symbols from Google's symbol server
(`chromium-browser-symsrv.commondatastorage.googleapis.com`) instead: about
1.1 GB, taking about 6 GB on disk for each Chrome version. Google sees your IP
address and which Chrome build you use. Restart Chrome to apply.

The symbols are kept in Windhawk's Symbols folder
(`C:\ProgramData\Windhawk\Engine\Symbols` for a regular install). Symbols for
old Chrome versions aren't removed automatically; delete their folders to free
disk space. If you turn the mod off or update it during a download, Windhawk
waits until the download finishes.

## Good to know

- With vertical tabs, the effect shows behind the tab strip on the side of the
  window too. When the collapsed strip expands over the page while you point
  at it, the effect can't show through the page, so the strip becomes
  translucent over a blurred view of the page instead. In Helium, the page
  isn't blurred.
- When a Chrome window isn't focused, Windows shows the backdrop as a plain
  color. It returns when you click the window.
- The tint follows the Windows light or dark mode.
- If you use a Chrome theme with a background image, the image isn't shown
  behind the tab strip; the Windows effect is shown there instead.
- If something looks wrong, disable the mod and restart Chrome to get the
  original look back.

## Credits

Hiding the duplicate caption buttons and loading symbols in the background are
adapted from [Brave Acrylic](https://windhawk.net/mods/brave-acrylic) by
bardelyne (MIT), which also showed the way for an author-hosted symbol cache.
